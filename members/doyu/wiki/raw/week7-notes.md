# 7주차 실습 메모

환경: 6주차와 같음 (M3 맥북, Docker Desktop 8GB, kind 3노드 `study`). 팀 프로젝트는 하지 않고 각자 진행해서, 1~6주차 결과를 혼자 하나의 RAG API로 합쳤다.

## 6주차에서 바꾼 것 (`week7/`)
| 바꾼 것 | 이유 |
| --- | --- |
| `POST /search` 추가 (검색만, LLM 없음) | 클러스터 안 API를 질문 30개로 채점하려고. `/ask`로 하면 질문마다 Claude 호출 비용 |
| 요청 로그 (JSON 한 줄: 질문, 청크 ID, 출처, 시간, 캐시 여부) | 어떤 청크로 답했는지 나중에 확인하려고 |
| `reindex.py`가 색인 버전을 `/data/index/VERSION`에 기록, API가 캐시 키에 넣음 | 6주차엔 재적재 후 Redis `FLUSHALL`을 손으로 했다 |
| 레플리카 1 → **2**, `maxSurge 1, maxUnavailable 0` | Pod를 지워도 서비스가 계속되게. vector/hybrid는 Pod당 약 1.4GB라 업데이트 중 3개까지 8GB 안에 들어간다 |
| 메모리 request 3Gi → 1500Mi | 3Gi면 업데이트 중 Pod 3개의 request 합 9Gi가 노드 할당량 7.7GB를 넘어 세 번째 Pod가 `Pending`될 것으로 계산 (직접 보진 않음) |
| `PRELOAD_RERANKER: "false"` | CPU 노드에선 리랭커를 안 쓰니 2GB와 160초를 아낌 |
| `HYBRID_WEIGHTS` ConfigMap | 벡터 0.7 : BM25 0.3 (4주차에 고른 값) |

## 클러스터 다시 띄우기
- 6주차 클러스터는 예약 작업으로 12/1에 지워져서 다시 만듦 (26초)
- 이미지 `doyu-rag:7.0`: torch 레이어는 캐시라 빌드 1초, `kind load` 2분 20초
- 첫 reindex Job: **31분 37초** (모델 받기·올리기 690초, 청크 198개 임베딩 1,207초 = 청크당 6.1초). 6주차(16분 26초)의 두 배. 그사이 `kubectl wait`이 `http2: client connection lost`로 두 번 끊김 → 맥이 잠깐 잠들었던 것으로 보임. 다음엔 `caffeinate`로 막기
- 두 API Pod는 PVC가 있는 `study-worker2`에 함께 배치, 26초 만에 Ready

## 클러스터 안 API 채점 (`eval_api.py`, 팀 질문셋 30개)
채점 규칙은 팀 `evaluate.py`와 같다 (페이지 단위, 같은 페이지는 처음 것만)

| 구성 | Recall@5 | MRR@5 | 질문당 검색 |
| --- | --- | --- | --- |
| vector (기준선) | 0.933 | 0.734 | 290ms |
| hybrid 0.7:0.3 | 1.000 | 0.783 | 291ms |
| vector, `rag-evaluation_mingi` 제외 | 0.967 | 0.754 | 348ms |
| **hybrid, `rag-evaluation_mingi` 제외** | **1.000** | **0.800** | 475ms |

- 검색 방식은 ConfigMap `RETRIEVER`만 바꾸고 `rollout restart` (47초, 새 Pod가 Ready된 뒤 옛 Pod를 내려서 끊김 없음). 이미지는 그대로
- `rag-evaluation_mingi`(평가 질문 원문이 든 페이지)를 위키 ConfigMap에서 빼고 reindex → **16초**, `removed 8`, 임베딩 0개. 6주차에 만든 "바뀐 것만" 덕분
- 질문 30개면 한 문제가 MRR 약 0.033. 최종(hybrid, 페이지 제외)은 기준선보다 +0.066 = 약 2문제
- 위키 페이지가 늘면 점수도 움직인다. 6주차 페이지(`k8s-configmap-secret-pvc_doyu`)가 들어오자 q01(비밀 키를 코드에 적으면?)에서 그 페이지가 2위로 들어와 정답(`api-key-env_mingi`)이 5위 → 순위 밖

### port-forward는 Pod 하나로만 간다
- `kubectl port-forward svc/rag-api`로 30개를 보냈더니 30개 모두 한 Pod(`"pods": {"rag-api-...-8rgwh": 30}`)
- port-forward는 Service를 거치지 않고, 시작할 때 Service 뒤의 Pod 하나를 골라 거기에 붙는다. 분산을 보려면 클러스터 안에서 Service 이름으로 호출해야 한다 (아래)

## Pod 하나 지우기 (완료 기준)
클러스터 안 `curlimages/curl` Pod에서 0.25초마다 `POST http://rag-api:8000/search`, 240번. 10초 뒤 API Pod 하나 삭제

| 결과 | 값 |
| --- | --- |
| 요청 성공 | **240 / 240** (실패 0) |
| 새 Pod Ready | 약 21초 |
| 요청이 간 Pod | 남은 Pod 144개, 새 Pod 87개, 지운 Pod 나머지 |

- 5주차에 넣은 readinessProbe + preStop `sleep 5`가 그대로 효과: 지워지는 Pod가 먼저 Service 목록에서 빠지고, 새 Pod는 색인을 올린 뒤에야 요청을 받는다

## `/ask` 끝까지
- "위키를 고친 뒤 벡터 DB를 다시 채우려면 어떻게 해?" → 4,727ms (검색 944ms + Claude), 출처 `k8s-configmap-secret-pvc_doyu` 등. 같은 질문 두 번째는 Redis에서 1ms
- 답에 "Job을 구체적으로 어떻게 작성하는지는 위키에 없습니다"가 붙음: 최소 예제가 든 청크가 상위 5개에 안 들어와서. 지어내지 않고 모른다고 하는 건 맞는 동작
- 로그 예: `{"event": "ask", "pod": "rag-api-…-wxlc2", "question": "…", "cached": false, "chunk_ids": ["embedding-sentence-transformers_mingi-1", "k8s-configmap-secret-pvc_doyu-1", …], "retrieval_ms": 944.0, "total_ms": 4727.0}`

## 하지 않은 것
- 팀 프로젝트 통합, 데모데이 (각자 진행)
- 리랭커를 클러스터에서 쓰기 (CPU에서 질문당 24~36초)
- 모니터링(Prometheus), HPA

## 참고 링크
- https://kubernetes.io/docs/tasks/access-application-cluster/port-forward-access-application-cluster/
- https://kubernetes.io/docs/concepts/workloads/controllers/deployment/#rolling-update-deployment
- https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/
