<!-- merge_wiki.py 자동 생성: 원본 members/doyu/wiki/pages/k8s-configmap-secret-pvc.md . 수정은 원본에서 하세요 -->

# ConfigMap, Secret, PVC로 RAG 앱 배포하기

## 한 줄 정의
**ConfigMap**은 코드 밖에 둔 설정값, **Secret**은 API 키 같은 민감한 값, **PVC**(PersistentVolumeClaim)는 Pod가 사라져도 남는 디스크를 달라는 요청이다. 이미지는 그대로 두고 이 셋만 바꿔서 같은 앱을 다르게 돌린다.

## 왜 필요한가
- 4주차 `/ask`는 설정(`RETRIEVER`)과 키를 `.env`에, 모델과 색인을 `-v` 마운트에 뒀다. k8s에서는 이것들을 각각 ConfigMap, Secret, PVC로 옮긴다.
- 임베딩 모델(bge-m3)과 리랭커는 합쳐 4.3GB, CPU로 청크 187개를 임베딩하면 10분이다. Pod가 재시작될 때마다 이걸 다시 하면 안 되니 PVC에 둔다 (첫 적재 16분 → 다음 Pod는 21초 만에 Ready).
- 위키가 바뀌면 API를 다시 빌드하지 않고 Job 한 번으로 색인만 다시 채운다. 바뀐 청크만 임베딩하게 해서 변화가 없으면 22초.

| Docker / compose | Kubernetes | 이번 주에 넣은 것 |
| --- | --- | --- |
| `environment:`, `.env` | ConfigMap → `envFrom` | `RETRIEVER`, `TOP_K`, `LLM_MODEL`, `CHUNK_SIZE` |
| `.env`의 키 | Secret → `envFrom` | `ANTHROPIC_API_KEY` |
| `-v 이름:/경로` (named volume) | PVC + StorageClass | 모델 캐시 `/data/models`, Chroma 색인 `/data/index` |
| `-v ./wiki:/wiki` (bind mount) | ConfigMap을 볼륨으로 | 팀 위키 `.md` 35개 (192KB) |
| `docker run --rm` 일회성 실행 | Job | `reindex.py` |
| `healthcheck:` | startup / liveness / readiness probe | `/health`, `/ready` |

## 최소 예제
```yaml
envFrom:
  - configMapRef: {name: rag-config}   # 설정
  - secretRef: {name: rag-secret}      # API 키
volumeMounts:
  - {name: data, mountPath: /data}     # 모델 + 색인
volumes:
  - name: data
    persistentVolumeClaim: {claimName: rag-data}
```
```bash
kubectl -n rag create secret generic rag-secret --from-env-file=week6/.env    # 키는 파일에서 바로, 저장소에는 안 올림
kubectl -n rag create configmap wiki-docs --from-file=team/wiki --dry-run=client -o yaml | kubectl apply --server-side -f -
kubectl apply -f week6/k8s/reindex-job.yaml        # 위키 → 색인
kubectl -n rag rollout restart deploy/rag-api      # 새 색인, 새 설정 읽기
```

## 내가 막힌 점
- **ConfigMap을 고쳐도 돌고 있는 Pod는 그대로**다. 환경변수는 Pod가 뜰 때 한 번 읽히기 때문에 `rollout restart`를 해야 반영된다.
- **Job은 같은 이름이 남아 있으면 `apply`해도 다시 돌지 않는다** (`job.batch/reindex unchanged`). `ttlSecondsAfterFinished: 60`으로 끝난 Job을 지워지게 했다.
- **PVC가 `Pending`에서 안 넘어가서** 고장인 줄 알았는데, kind 기본 StorageClass가 `WaitForFirstConsumer`라 그 PVC를 쓰는 Pod가 생길 때 비로소 디스크가 만들어진다. local-path라 디스크가 노드 한 대에 생기고, 그 PVC를 쓰는 Pod(Job, API)는 전부 그 노드로 간다.
- **Secret은 암호화가 아니다.** base64로 바꿔 둔 것뿐이라 권한만 있으면 `kubectl get secret -o yaml`로 그대로 읽힌다. 그래서 Secret YAML은 저장소에 올리지 않고 `.env`에서 바로 만든다.
- **liveness와 readiness를 같은 주소로 두면 안 된다.** 색인이 비었을 때 liveness까지 실패하면 k8s가 Pod를 계속 재시작한다. `/health`는 "프로세스가 살아 있나", `/ready`는 "색인이 준비됐나"로 나눴다.
- 모델을 메모리에 올리는 동안은 `/health`도 응답이 없어서 liveness가 Pod를 죽일 수 있다. `startupProbe`로 최대 5분 기다린다.
- **색인을 다시 채워도 돌고 있는 API는 옛 색인(청크 187개)을 계속 쓴다.** 재시작 뒤에야 197개. 그리고 Redis에 남은 옛 답도 지워야(`FLUSHALL`) 새 페이지가 답에 들어간다.
- ConfigMap 한 줄로 리랭커를 켰더니 CPU뿐인 노드에서 검색만 **질문당 24~36초**(맥 GPU에서는 3.2초). 코드는 안 바꾸고 ConfigMap만 `vector`로 되돌렸다.

## 출처
- Kubernetes 문서, ConfigMaps: https://kubernetes.io/docs/concepts/configuration/configmap/
- Kubernetes 문서, Secrets: https://kubernetes.io/docs/concepts/configuration/secret/
- Kubernetes 문서, Persistent Volumes: https://kubernetes.io/docs/concepts/storage/persistent-volumes/
- Kubernetes 문서, Jobs (TTL): https://kubernetes.io/docs/concepts/workloads/controllers/job/
- Kubernetes 문서, Liveness, Readiness and Startup Probes: https://kubernetes.io/docs/concepts/configuration/liveness-readiness-startup-probes/
- 직접 실습: [week6-notes.md](../../members/doyu/wiki/raw/week6-notes.md)
