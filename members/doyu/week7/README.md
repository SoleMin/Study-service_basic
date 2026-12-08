# 7주차: 팀 위키 RAG API (k8s 최종본)

팀 위키(`team/wiki/`)에 질문하면 출처와 함께 답하는 RAG API를 kind 클러스터에 올린 최종본이에요. 팀 프로젝트 대신 혼자 1~6주차 결과를 하나로 합쳤어요.

## 구조도

```mermaid
flowchart LR
    U["사용자"] -->|"port-forward 8000"| SVC["Service rag-api"]
    subgraph K["kind 클러스터 study / namespace rag"]
        SVC --> A1["rag-api Pod 1"]
        SVC --> A2["rag-api Pod 2"]
        A1 & A2 -->|"같은 질문이면 바로 답"| R[("Redis<br/>답변 캐시")]
        A1 & A2 -->|"읽기"| PVC[("PVC rag-data<br/>/data/models: bge-m3<br/>/data/index: Chroma + VERSION")]
        J["reindex Job"] -->|"바뀐 청크만 임베딩"| PVC
        WIKI["ConfigMap wiki-docs<br/>팀 위키 .md"] --> J
        CM["ConfigMap rag-config<br/>RETRIEVER, TOP_K 등"] -.->|"환경변수"| A1 & A2 & J
        SEC["Secret rag-secret<br/>ANTHROPIC_API_KEY"] -.->|"환경변수"| A1 & A2
    end
    A1 & A2 -->|"답변 생성"| C["Claude API"]
```

| 구성 요소 | 역할 | 파일 |
| --- | --- | --- |
| reindex Job | 위키 → 청크(ID, 내용 해시) → bge-m3 → Chroma. 바뀐 청크만 임베딩하고 색인 버전을 `VERSION`에 기록 | `reindex.py`, `k8s/reindex-job.yaml` |
| rag-api (2개) | 하이브리드 검색(벡터 0.7 + BM25 0.3, RRF) → Claude 생성, 출처 반환 | `app/main.py`, `k8s/rag-api.yaml` |
| Redis | 답변 캐시. 키에 색인 버전이 들어가서 위키가 바뀌면 옛 답을 안 씀 | `k8s/redis.yaml` |
| ConfigMap / Secret / PVC | 설정 / API 키 / 모델·색인 | `k8s/configmap.yaml`, `k8s/secret.example.yaml`, `k8s/pvc.yaml` |

## API

| 엔드포인트 | 하는 일 |
| --- | --- |
| `GET /health` | liveness: 프로세스가 살아 있나 |
| `GET /ready` | readiness: 색인이 준비됐나 (청크 수, 색인 버전, 검색 방식) |
| `POST /search` | 검색만 (LLM 없음). 채점용 |
| `POST /ask` | 검색 + Claude 답변 + 출처, Redis 캐시 |

요청마다 `{"event": "ask", "question", "chunk_ids", "sources", "retrieval_ms", "total_ms", "cached"}` 한 줄이 로그로 남아요 (`kubectl -n rag logs -l app=rag-api`).

## 점수 (질문 30개, 클러스터 안 API를 `eval_api.py`로 채점)

| 구성 | Recall@5 | MRR@5 | 질문당 검색 |
| --- | --- | --- | --- |
| 기준선: vector (bge-m3, 500/50, k=5) | 0.933 | 0.734 | 290ms |
| hybrid (vector 0.7 + BM25 0.3) | 1.000 | 0.783 | 291ms |
| vector, 평가 질문이 든 페이지 제외 | 0.967 | 0.754 | 348ms |
| **hybrid, 평가 질문이 든 페이지 제외 (최종)** | **1.000** | **0.800** | 475ms |
| rerank (6주차, CPU 노드) | — | — | 24~36초라 제외 |

- 질문 30개면 한 문제가 MRR 약 0.033. 최종 구성은 기준선보다 0.066 (약 2문제) 높아요
- 문서가 바뀌면 점수도 바뀌어요: 6주차 위키 페이지(`k8s-configmap-secret-pvc_doyu`)가 추가되자 q01(비밀 키를 코드에 적으면?)에서 그 페이지가 2위로 들어오고 정답이 5위 → 순위 밖으로 밀렸어요

## 완료 기준 확인

| 기준 | 결과 |
| --- | --- |
| 클러스터에 배포된 API가 질문셋에 출처와 함께 답한다 | 30개 모두 `/search`로 채점, `/ask`는 답 + `sources` |
| Pod 하나를 지워도 서비스가 계속된다 | 0.25초마다 요청 240개 중 Pod 삭제 → **240개 모두 200** |
| 기준선 대비 점수 표 | 위 표 |

## 실행

```bash
kind create cluster --config week5/kind-config.yaml
docker build -t doyu-rag:7.0 week7 && kind load docker-image doyu-rag:7.0 --name study
kubectl apply -f week7/k8s/00-namespace.yaml -f week7/k8s/configmap.yaml -f week7/k8s/pvc.yaml -f week7/k8s/redis.yaml
kubectl -n rag create secret generic rag-secret --from-env-file=week7/.env
kubectl -n rag create configmap wiki-docs --from-file=<위키 폴더> --dry-run=client -o yaml | kubectl apply --server-side -f -
kubectl apply -f week7/k8s/reindex-job.yaml          # 처음 16~32분, 이후엔 바뀐 청크만
kubectl apply -f week7/k8s/rag-api.yaml
kubectl -n rag port-forward svc/rag-api 8000:8000
python3 week7/eval_api.py --questions ../Study-service_basic/team/eval/questions.jsonl --show-misses
```

자세한 과정과 숫자는 [week7-notes](../wiki/raw/week7-notes.md)에 있어요.
