# 6주차: RAG 앱 k8s 배포

4주차 `/ask` 이미지를 거의 그대로 kind 클러스터에 올렸다. 4주차 코드는 고치지 않았고, 재적재 스크립트 `reindex.py` 하나만 이미지에 더했다.

| 필수 과제 | 한 것 | 파일 |
|---|---|---|
| Secret / ConfigMap | API 키는 Secret(`.env` 에서 키 한 줄만 뽑아 명령으로 생성), `LLM_MODEL`·`WIKI_DIR`·`HF_HOME` 은 ConfigMap | `k8s/configmap.yaml` |
| PVC | PVC 하나를 `subPath` 로 두 칸: `chroma` → `/app/chroma_db`, `hf` → `/data/hf` (모델 캐시) | `k8s/pvc.yaml` |
| probe | `/health` 로 startup(최대 5분) / readiness / liveness | `k8s/rag-api.yaml` |
| 재적재 Job | 위키 ConfigMap → 청크 → 임베딩 → PVC의 Chroma. 끝나고 10분 뒤 자동 삭제 | `reindex.py`, `k8s/reindex-job.yaml` |
| k8s 질문 5개 | q31~q35 (정답: 내 5주차 페이지 3개, 도유 님 6주차 페이지 2개) | `questions-k8s.jsonl` |



## 측정값 (2026-11-30, 이 PC, kind 노드 1개, k8s v1.37.0, 각 1회)

| 항목 | 값 |
|---|---|
| `kind load docker-image rag-api:week6` | 294초 |
| 재적재 Job 1회차 (모델 없음, 위키 1판) | 전체 33분: 모델 다운로드+로드 587.7초, 청크 187개 저장 1345.9초 |
| 재적재 Job 2회차 (모델 PVC에 있음, 위키 2판) | 전체 419초: 모델 로드 27.2초, 청크 204개 저장 357.3초 |
| API 첫 배포 → Ready | 59초 (그중 startup probe 실패 10번, 약 45초 = 모델 로드) |
| `rollout restart` → 완료 | 16초 |
| Pod 삭제 → 새 Pod Ready | 15.6초, 바로 `/ask` 답 + 출처 (2.96초) |
| `/ask` 응답 (port-forward) | 배포 뒤 첫 요청 32.6초, 이후 2.3~3.8초 |
| 재적재 중 / 재적재 후 재시작 전 `/ask` | HTTP 500 (`Collection ... does not exist`), Pod는 계속 Ready |
| k8s 질문 5개, 검색만 (Pod 안에서 `retrieval_check.py`) | 4개 1위, 1개 5위 밖 (q33) → Recall@5 0.8, MRR@5 0.8 |
| k8s 질문 5개, `/ask` 출처에 정답 있음 | 3/5 (q33 검색 실패, q34 검색은 1위인데 답에 "위키에 없는 내용" 이 섞여 출처가 비워짐) |
| Secret 값 | base64만 풀면 `.env` 키와 같음 (화면에 출력하지 않고 비교만) |

## 실행 (week6 폴더, Docker Desktop 켜고)

```powershell
# 0. 이미지: 4주차 이미지 위에 reindex.py 만 더함
docker build -t rag-api:week4 ..\week4
docker build -t rag-api:week6 .
kind create cluster --name study
kind load docker-image rag-api:week6 --name study

# 1. Secret: .env 에서 키 한 줄만 (설정값이 섞여 있어서). 값은 화면에 안 나옴
Select-String '^ANTHROPIC_API_KEY=' ..\week4\.env | % Line | Set-Content key.env
kubectl create secret generic llm-key --from-env-file=key.env; Remove-Item key.env

# 2. 설정, 디스크, 위키
kubectl apply -f k8s/configmap.yaml -f k8s/pvc.yaml
kubectl create configmap wiki --from-file=<팀저장소>\team\wiki --dry-run=client -o yaml | kubectl apply -f -

# 3. 재적재 Job (처음엔 모델 다운로드 포함 약 30분) → 끝난 뒤 API
kubectl apply -f k8s/reindex-job.yaml
kubectl wait --for=condition=complete job/reindex --timeout=45m
kubectl apply -f k8s/rag-api.yaml

# 4. 확인
kubectl port-forward svc/rag-api 8080:80
python ask_client.py "Redis 캐시의 TTL은 왜 두는 거야?"
python ask_client.py --file questions-k8s.jsonl
kubectl exec -i deploy/rag-api -- python - < retrieval_check.py   # 검색만 (PowerShell은 Get-Content ... | kubectl exec -i ...)
```

**위키가 바뀌면**: 2번의 wiki ConfigMap 명령 → `kubectl apply -f k8s/reindex-job.yaml` → `kubectl rollout restart deploy/rag-api`


