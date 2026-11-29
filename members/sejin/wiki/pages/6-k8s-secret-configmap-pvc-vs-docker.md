# Secret, ConfigMap, PVC, Job은 Docker의 무엇인가

## 한 줄 정의

이미지 rebuild를 막기 위해 여러 값들을 이미지에 연결하는 것을 k8s는 종류별로 처리한다. API key등은 Secret, 설정은 ConfigMap, Pod가 사라져도 남아야 하는 데이터는 PVC, 한 번 실행하고 끝나는 일은 Job

## 왜 필요한가
- Secret: 키를 이미지에 바로 넣으면 외부에 유출되는 데다, 변경 시 rebuild를 해 줘야 한다.
- ConfigMap: 설정도 마찬가지로 이미지에 넣어버리면 변경 시 rebuild해야 한다.
- PVC : Pod는 지우면 안의 파일도 사라지기 때문에 계속 유지되어야 하는 파일(모델, 벡터 DB)을 PVC라는 Pod 밖 디스크에 저장한다.
- Job: 재적재와 같은 작업은 한 번 하고 끝내는 일이기에, 끝나면 다시 띄우는 Deployment가 아니라 끝나면 멈추는 Job으로 실행한다.

## 최소 예제

```yaml
# rag-api.yaml 일부: 키, 설정, 디스크를 밖에서 넣는다
envFrom:
  - configMapRef: { name: rag-config }
  - secretRef: { name: llm-key }
volumeMounts:
  - { name: data, mountPath: /app/chroma_db, subPath: chroma }   # PVC 하나를 두 칸으로
  - { name: data, mountPath: /data/hf, subPath: hf }
```

실행 결과 (2026-11-30, kind 노드 1개, k8s v1.37.0, 각 1회):

```
reindex Job 1회차: [1] 모델 준비 587.7초  [3] /wiki -> 청크 187개 저장 1345.9초
reindex Job 2회차: [1] 모델 준비 27.2초   [3] /wiki -> 청크 204개 저장 357.3초   ← 모델이 PVC에 남아 있음
Pod 삭제 → 새 Pod Ready 15.6초 → /ask 답 + 출처 2.96초
```

## 내가 막힌 점

- PVC가 계속 `Pending` → 고장이 아니라 `WaitForFirstConsumer`. 쓰는 Pod가 생겨야 디스크를 만든다
- Secret은 암호화가 아니다. base64만 풀면 `.env` 의 키와 똑같았다. 그래서 Secret YAML은 저장소에 올리지 않고 명령으로 만든다
- 끝난 Job은 남아 있어서 같은 YAML을 `apply` 해도 `unchanged`. `ttlSecondsAfterFinished` 로 자동으로 지워지게 했다
- 재적재 중, 그리고 재적재가 끝난 뒤에도 돌고 있는 API는 500 (`Collection does not exist`). 시작할 때 연 컬렉션을 계속 쥐고 있어서 `rollout restart` 가 필요했다. 그동안 `/health` 는 멀쩡해서 Pod는 계속 Ready였다
- 모델 로드 약 45초 동안 `/health` 도 응답이 없다. startupProbe가 없으면 liveness가 그 사이에 컨테이너를 죽인다
- `create` 로 만든 ConfigMap에 나중에 `apply` 하면 없어진 키가 안 지워진다. 처음부터 `--dry-run=client -o yaml | kubectl apply -f -` 로 만든다

## 출처

- Kubernetes 문서, ConfigMaps: https://kubernetes.io/docs/concepts/configuration/configmap/
- Kubernetes 문서, Secrets: https://kubernetes.io/docs/concepts/configuration/secret/
- Kubernetes 문서, Persistent Volumes: https://kubernetes.io/docs/concepts/storage/persistent-volumes/
- Kubernetes 문서, Jobs (TTL): https://kubernetes.io/docs/concepts/workloads/controllers/job/
- Kubernetes 문서, Liveness, Readiness and Startup Probes: https://kubernetes.io/docs/concepts/configuration/liveness-readiness-startup-probes/
