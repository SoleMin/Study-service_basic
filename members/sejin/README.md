# 최세진 (sejin)

## 주차별 결과물

| 주차 | 폴더 | 내용 | 상태 |
| --- | --- | --- | --- |
| 1 | `week1/` | Dockerfile 빌드·실행, -v -p 실습, slim + .dockerignore 크기 비교 | 완료 |
| 2 | `week2/` | 스터디 Q&A API: FastAPI + Redis 캐시 + compose + 스트리밍 | 완료 |
| 3 | `week3/` | 팀 위키 RAG: bge-m3 + Chroma 검색, LCEL로 답 + 출처, Recall@5 / MRR@5 평가, `app/main.py` 명령줄 실행 | 완료 |
| 4 | `week4/` | 리랭커(bge-reranker-v2-m3) 비교: MRR@5 0.759 → 0.830 (후보 10개), 질문당 10초로 채택 보류. FastAPI `/ask` (lifespan, 답 + 출처), Docker 이미지 (모델·DB는 볼륨) | 완료 |
| 5 | `week5/` | kind 클러스터에 nginx와 2주차 FastAPI + Redis 배포. 자동 복구 k8s 0.9초 vs compose 안 채움, 교체 중 실패 800번 중 7 → preStop으로 0, Service 분배 53:47 | 완료 |
| 6 | `week6/` | 4주차 /ask를 kind에 배포: Secret·ConfigMap·PVC·probe·재적재 Job. Pod 삭제 후 15.6초에 다시 답함, 재적재 중엔 500 → rollout restart 필요 | 완료 |

## 위키 페이지

| 페이지 | 팀 위키 반영 |
| --- | --- |
| `wiki/pages/1-docker-concepts.md` | `team/wiki/1-docker-concepts_sejin.md` |
| `wiki/pages/2-fastapi-redis-async.md` | `team/wiki/2-fastapi-redis-async_sejin.md` |
| `wiki/pages/3-rag-basics.md` | `team/wiki/3-rag-basics_sejin.md` |
| `wiki/pages/4-reranker.md` | 아직 (개인 위키) |
| `wiki/pages/5-k8s-desired-state.md` | 아직 (개인 위키) |
| `wiki/pages/6-k8s-secret-configmap-pvc-vs-docker.md` | 아직 (개인 위키) |
