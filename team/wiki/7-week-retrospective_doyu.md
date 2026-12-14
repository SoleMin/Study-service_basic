<!-- merge_wiki.py 자동 생성: 원본 members/doyu/wiki/pages/7-week-retrospective.md . 수정은 원본에서 하세요 -->

# 7주 회고: Docker에서 k8s 위 RAG API까지

## 한 줄 정의
7주 동안 Python 앱 이미지 하나(1주차)에서 시작해, 팀 위키에 질문하면 출처와 함께 답하는 RAG API를 kind 클러스터에 올리기(7주차)까지 직접 실습하고 숫자로 확인한 기록이다.

## 무엇을 만들었나
| 주차 | 결과물 | 다음 주에 이어진 것 |
| --- | --- | --- |
| 1 | `python:3.11-slim` 이미지, 빌드 캐시 순서 | 모든 주차의 Dockerfile |
| 2 | FastAPI + Redis TTL 캐시 (compose) | 6·7주차 RAG 답변 캐시 |
| 3 | bge-m3 + Chroma + Claude RAG, 질문 20개 채점 | 팀 질문셋과 평가 방식 |
| 4 | BM25·하이브리드·리랭커 비교, `/ask` + Docker (발표) | 검색 방식 결정, API 골격 |
| 5 | kind 3노드, Deployment·Service, 무중단 롤링 | probe와 preStop |
| 6 | ConfigMap·Secret·PVC, 재적재 Job, Redis 캐시 | 7주차 배포 구성 그대로 |
| 7 | 레플리카 2개, `/search`로 클러스터 안 채점(hybrid MRR@5 0.800, 기준선 0.734), Pod 삭제 중 요청 240/240 성공 | — |

## 배운 것
- **숫자로 확인하기 전에는 결론 내지 않는다.** 질문이 25개면 한 문제가 MRR 0.02다. 4주차 하이브리드의 +0.007은 한 문제도 안 되는 차이였다. 그런데 7주차에 k8s 질문 5개가 더해진 30개로 다시 재니 하이브리드가 +0.049(약 1.5문제)였다. 질문셋이나 문서가 바뀌면 예전 결론도 다시 재야 한다.
- **데이터부터 의심한다.** 평가 질문 원문이 든 위키 페이지가 검색 대상에 섞여서 모든 점수가 틀어져 있었다 (BM25 0.688 → 빼니 0.783).
- **무거운 일은 한 번만.** 이미지 레이어 순서(1주차), Redis 캐시(2주차), 색인 디스크 저장(4주차), 모델·색인 PVC(6주차), 바뀐 청크만 임베딩(6주차) 모두 같은 생각이다.
- **같은 기법도 하드웨어에 따라 답이 바뀐다.** 리랭커는 맥 GPU에서 질문당 3.2초로 쓸 만했지만, GPU 없는 kind 노드에서는 24~36초라 버렸다.
- **"원하는 상태를 적어 두면 컨트롤러가 맞춘다"** (k8s). 그래서 설정, 키, 디스크를 이미지 밖으로 빼면 이미지 하나로 여러 환경을 돌릴 수 있다.

## 어려웠던 것
- 환경 문제가 코드 문제보다 오래 걸렸다: conda가 앞선 PATH(0주차), 빈 `.env` 값이 기본값을 덮어씀(3·4주차), Docker Desktop이 꺼져 있음.
- Mac Docker와 kind에는 GPU가 없다. 4주차 컨테이너는 임베딩만 2시간 넘게 돌았다.
- 무중단 배포는 "새 Pod 쪽"(readiness)과 "꺼지는 Pod 쪽"(preStop) 둘 다 막아야 했다. 한쪽만 하면 60개 중 1개가 꼭 실패했다.
- Docker 메모리 8GB 안에서 모델 Pod를 몇 개 띄울지 계산해야 했다 (리랭커 Pod 3.1GB, 벡터만 1.4GB).

## 다음에 해볼 것
- 리랭커를 GPU 노드나 작은 모델(또는 ONNX 양자화)로 다시 재 보기
- 캐시 히트율, 응답 시간을 Prometheus로 모아 보기 (지금은 JSON 로그만)
- 질문셋을 100개 이상으로 늘려서 작은 차이도 판단할 수 있게 하기
- HPA로 부하에 따라 Pod 늘리기, 에이전트 트랙(검색을 도구로 쓰는 ReAct)

## 출처
- 주차별 기록: [PROGRESS.md](https://github.com/DoyuIm/ai-engineering-study/blob/main/PROGRESS.md)
- 실습 메모: [week1](../../members/doyu/wiki/raw/week1-notes.md) · [week2](../../members/doyu/wiki/raw/week2-notes.md) · [week3](../../members/doyu/wiki/raw/week3-notes.md) · [week4](../../members/doyu/wiki/raw/week4-notes.md) · [week5](../../members/doyu/wiki/raw/week5-notes.md) · [week6](../../members/doyu/wiki/raw/week6-notes.md) · [week7](../../members/doyu/wiki/raw/week7-notes.md)
