# 6주차 실습 메모

환경: M3 맥북, Docker Desktop (VM 메모리 8GB, CPU 8개), kind v0.33.0 (Kubernetes v1.37.0), 5주차와 같은 3노드 클러스터 `study`

## 구성 (`week6/`)
| 파일 | 역할 |
| --- | --- |
| `reindex.py` | 위키 → 청크 → 바뀐 청크만 임베딩 → Chroma(`/data/index`). 모델 두 개도 `/data/models`에 받아 둠 |
| `app/main.py` | 4주차 `/ask`에서 색인 만들기를 뺀 버전. `/health`(liveness)와 `/ready`(readiness) 분리, Redis 캐시 |
| `k8s/configmap.yaml` | `RETRIEVER`, `TOP_K`, `CANDIDATES`, `LLM_MODEL`, `CHUNK_SIZE`, `CHUNK_OVERLAP`, `REDIS_HOST`, `CACHE_TTL` |
| `k8s/secret.example.yaml` | 예시만. 실제는 `kubectl create secret generic rag-secret --from-env-file=week6/.env` |
| `k8s/pvc.yaml` | `rag-data` 10Gi, ReadWriteOnce (kind 기본 local-path) |
| `k8s/reindex-job.yaml` | Job, `ttlSecondsAfterFinished: 60` |
| `k8s/rag-api.yaml` | Deployment(1개) + Service, startup/liveness/readiness probe, preStop |
| `k8s/redis.yaml` | 선택 과제: 2주차 Redis를 RAG 캐시로 |

- 위키는 ConfigMap `wiki-docs`(팀 위키 `.md` 35개, 192KB)를 Job에 볼륨으로 붙임. ConfigMap은 1MB까지라 지금 크기면 충분
- `kubectl apply`로 큰 ConfigMap을 올리면 `last-applied-configuration` 주석 한도(256KB)에 걸릴 수 있어 `--server-side`로 올림

## 띄우는 순서
```bash
kind create cluster --config week5/kind-config.yaml                       # 26초
docker build -t doyu-week6-rag:1.0 week6                                  # 2분 40초, 2.8GB
kind load docker-image doyu-week6-rag:1.0 --name study                    # 3분 (노드 3개에 복사)
kubectl apply -f week6/k8s/00-namespace.yaml -f week6/k8s/configmap.yaml -f week6/k8s/pvc.yaml -f week6/k8s/redis.yaml
kubectl -n rag create secret generic rag-secret --from-env-file=week6/.env
kubectl -n rag create configmap wiki-docs --from-file=../Study-service_basic/team/wiki --dry-run=client -o yaml | kubectl apply --server-side -f -
kubectl apply -f week6/k8s/reindex-job.yaml && kubectl -n rag wait --for=condition=complete job/reindex --timeout=40m
kubectl apply -f week6/k8s/rag-api.yaml
kubectl -n rag port-forward svc/rag-api 8000:8000
```

## PVC: 모델과 색인을 한 번만
- PVC를 만들자마자는 `Pending`. StorageClass가 `WaitForFirstConsumer`라서 Job Pod가 생길 때 `Bound`가 되고, 그 Pod가 뜬 노드(`study-worker`)에 디스크가 생긴다
- 그 뒤 API Pod도 스케줄러가 알아서 같은 `study-worker`에 배치 (local-path PV에 노드 제한이 걸려 있어서)

| 실행 | 걸린 시간 | 내역 |
| --- | --- | --- |
| 첫 reindex Job | **16분 26초** | 모델 받기·올리기 201초, 청크 187개 임베딩 608초(청크당 3.3초), 리랭커 받기 160초 |
| API Pod 처음 뜰 때 | 21초 (앱 준비 12.1초) | 모델은 PVC에서 읽기만 |
| API Pod 삭제 → 새 Pod Ready | **21초** | 다시 받지 않음 |
| reindex, 위키 변화 없음 | **22초** (임베딩 0.1초) | 187개 모두 unchanged |
| reindex, 새 페이지 1개 추가 | 43초 (임베딩 20.8초) | added 10, unchanged 187 |

- PVC 사용량 4.3GB (bge-m3 + bge-reranker-v2-m3 + Chroma)
- 4주차 Docker는 색인을 호스트에서 만들어 마운트해야 했는데, 이번엔 클러스터 안에서 Job이 직접 만들고, 바뀐 것만 다시 한다

## Job 다시 돌리기
- 끝난 Job이 남아 있을 때 `kubectl apply -f reindex-job.yaml` → `job.batch/reindex unchanged`, 아무것도 안 돈다
- Job의 Pod 템플릿은 바꿀 수 없고, 같은 내용이면 apply가 할 일이 없다고 판단
- `ttlSecondsAfterFinished: 60`: 끝나고 60초 뒤 Job이 지워져서 다음 apply가 새 Job을 만든다 (대신 로그도 60초 뒤 사라진다)

## 색인을 새로 채운 뒤
| 질문: "Job을 다시 apply했는데 unchanged라고 나오고 안 돌아. 왜 그래?" | chunks | 1위 출처 |
| --- | --- | --- |
| Job 직후, API 재시작 전 | 187 | `2-fastapi-redis-async_sejin` (새 페이지 못 찾음) |
| `kubectl rollout restart deploy/rag-api` 뒤 (20초) | 197 | **`k8s-configmap-secret-pvc_doyu`** |

- 돌고 있는 API는 켤 때 읽은 색인을 계속 쓴다 → 재시작 필요
- Redis 캐시에 남은 옛 답도 그대로 나오므로 `redis-cli FLUSHALL`로 비움 (캐시 키에 색인 버전이 없어서. 다음에 고칠 것)

## ConfigMap: 다시 빌드하지 않고 설정 바꾸기
- `kubectl patch configmap rag-config ... RETRIEVER=rerank` 직후 `/ready` → 여전히 `"retriever":"vector"`. 환경변수는 Pod가 뜰 때 한 번 읽힌다
- `rollout restart` 뒤 rerank로 바뀜 (리랭커까지 올리느라 앱 준비 51.2초, 노드 메모리 1.4GB → 3.1GB)

| 질문 | rerank 검색 시간 (CPU) | 전체 |
| --- | --- | --- |
| 무중단 배포 설정 (q30) | 36.0초 | 39.6초 |
| 직전 에러 보기 (q29) | 25.2초 | 28.7초 |
| 비밀 키를 코드에 적으면 (q01) | 24.3초 | 30.2초 |

- 맥 GPU(MPS)에서는 질문당 3.2초였던 리랭커가 kind 노드(CPU)에서는 8~11배 → 실사용 불가. ConfigMap만 `vector`로 되돌림
- vector일 때 `/ask` 전체 3.0~3.8초 (검색 0.8초 + Claude), 같은 질문 두 번째는 Redis에서 **1ms**

## probe
| 실험 | 결과 |
| --- | --- |
| `CHROMA_DIR`를 빈 폴더로 (색인 없음) | Pod `0/1 Running`, 재시작 0, EndpointSlice `ready:false` → Service가 요청 안 보냄. 로그 "색인이 비어 있어요" |
| 앱 프로세스를 `kill -STOP`으로 얼림 | liveness 3번 실패(10초 간격, 5초 타임아웃) → `Container api failed liveness probe, will be restarted`, 얼린 뒤 **63초**에 재시작, 81초에 다시 Ready |

- 63초인 이유: 실패 3번까지 약 35초 + 얼어 있는 프로세스는 종료 신호(SIGTERM)를 처리 못 해서 유예 시간(30초) 뒤 강제 종료
- readiness를 `/health`에 같이 걸었다면 색인이 없을 때 liveness도 실패 → 계속 재시작했을 것. 그래서 나눴다
- 모델 올리는 12~51초 동안은 `/health`도 응답이 없다 → `startupProbe`(5초 × 60번)가 끝날 때까지 liveness를 안 본다

## Secret
- 이미지 안 환경변수에 `ANTHROPIC_API_KEY` 없음 (`docker run --rm --entrypoint env doyu-week6-rag:1.0` → 0개)
- Pod 안에서는 설정돼 있음 (`envFrom: secretRef`)
- `kubectl get secret rag-secret -o jsonpath='{.data.ANTHROPIC_API_KEY}' | base64 -d` → 원래 키가 그대로 나온다. Secret은 암호화가 아니라 인코딩
- 그래서 Secret YAML은 저장소에 안 올리고, `.env`(gitignore)에서 바로 만든다. 저장소에는 `secret.example.yaml`만

## 메모리
- Docker VM 8GB를 노드 3대가 나눠 씀. API Pod 하나가 vector 1.4GB, rerank 3.1GB
- Pod 두 개를 동시에 띄우면 위험해서 `replicas: 1`, 업데이트는 `maxSurge: 0, maxUnavailable: 1` → 업데이트 동안 20초쯤 중단됨 (5주차의 무중단과 반대 선택)

## 질문셋에 k8s 질문 5개 (`week6/questions-k8s.jsonl`, q26~q30)
팀 위키의 k8s 페이지(`k8s-pod-deployment-service_doyu`) 기준. 문장을 그대로 베끼지 않고 바꿔 말함

| id | 질문 | 기준선(vector) 순위 |
| --- | --- | --- |
| q26 | Pod를 직접 만들지 않고 개수를 적어 두는 리소스를 쓰는 이유 | 1 |
| q27 | Pod IP가 바뀌는데 클러스터 안에서 어떻게 찾아가나 | 1 |
| q28 | 내가 빌드한 이미지를 kind에서 쓰려면 | 1 |
| q29 | 계속 죽었다 살아날 때 직전 에러는 어디서 | 3 |
| q30 | 바꾸는 동안 요청이 하나도 실패하지 않게 하려면 | 못 찾음 (리랭커로는 2위) |

- 30개 전체 기준선(팀 `evaluate.py`, 호스트): Recall@5 0.967, MRR@5 0.741
- q30은 "readiness", "preStop" 같은 단어 없이 물어서 벡터 검색이 Docker 페이지만 가져왔다

## 하지 않은 것
- HPA, 에이전트 트랙 (선택은 Redis 캐시 하나만)
- 캐시 키에 색인 버전 넣기 (지금은 재적재 후 `FLUSHALL`)

## 참고 링크
- https://kubernetes.io/docs/concepts/configuration/configmap/
- https://kubernetes.io/docs/concepts/configuration/secret/
- https://kubernetes.io/docs/concepts/storage/persistent-volumes/
- https://kubernetes.io/docs/concepts/workloads/controllers/job/
- https://kubernetes.io/docs/concepts/configuration/liveness-readiness-startup-probes/
- https://github.com/rancher/local-path-provisioner
