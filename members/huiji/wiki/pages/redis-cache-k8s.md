# Redis 캐시를 k8s에 붙이기 (Redis on Kubernetes)

## 한 줄 정의
Redis를 Deployment + Service로 띄우고, API가 질문을 키로 답변을 TTL과 함께 저장해 같은 질문에는 RAG/LLM 호출을 건너뛰게 하는 것 (cache-aside)

## 왜 필요한가
- 같은 질문마다 임베딩·검색·LLM 호출을 반복하면 느리고 비용이 든다. 캐시는 두 번째부터 수 ms로 답한다
- Pod는 죽으면 IP가 바뀌므로 Service가 고정 DNS 이름(`redis`)을 준다. compose의 서비스 이름과 같은 역할이다
- 캐시는 날아가도 다시 채우면 되므로 PVC가 필요 없고, Redis가 죽어도 API는 계속 동작해야 한다 (fail-open)

## 예제
전체 코드: `members/huiji/week6/` (`k8s/redis.yaml`, `k8s/configmap.yaml`, `app/cache.py`, `app/main.py`)

**1. Redis Deployment + Service**
```yaml
# Deployment: selector.matchLabels == template.labels == Service.selector (app: redis)
args: ["--maxmemory", "128mb", "--maxmemory-policy", "allkeys-lru", "--save", ""]
---
kind: Service
metadata:
  name: redis        # 이 이름이 곧 클러스터 DNS 이름
```

**2. 설정은 ConfigMap으로**
```yaml
data:
  REDIS_HOST: "redis"   # Service 이름
  CACHE_TTL: "3600"
```
Deployment에서 `envFrom: configMapRef`로 주입한다. 값을 바꾸면 `kubectl rollout restart`가 필요하다 (env는 Pod 시작 때만 읽힘).

**3. cache-aside + fail-open (`cache.py`)**
```python
key = "ask:" + sha256(설정값 + 정규화한 질문)   # 설정이 바뀌면 키도 바뀐다
hit = await cache.get(key)          # 있으면 바로 반환
...                                  # 없으면 RAG 실행 후 cache.set(key, value, ex=TTL)
# Redis 예외는 잡아서 miss로 처리, 연결 타임아웃은 1초
```

**4. 배포와 검증**
```powershell
docker build -t my-fastapi:1.4 app
kind load docker-image my-fastapi:1.4 --name study   # kind는 로컬 이미지가 안 보이므로 필수
kubectl apply -f k8s/redis.yaml -f k8s/configmap.yaml -f k8s/fastapi.yaml
kubectl exec deploy/redis -- redis-cli ping           # PONG
```
같은 `/ask`를 두 번 호출해 `cached=False`(느림) → `cached=True`(빠름)를 확인한다.
장애 테스트: `kubectl delete pod -l app=redis` 직후에도 `/ask`가 에러 없이 답하면 fail-open 성공.

**측정값** (`my-fastapi:1.4`, 같은 질문 "Deployment와 Pod의 차이는?")

| 호출 | cached | elapsed_ms |
|---|---|---|
| 1회차 | False | 3463 |
| 2회차 | True | 0 (1ms 미만, 정수로 버림) |

## 내가 막힌 점
> 직접 겪은 것만 남기고 나머지는 지우기. 아래는 자주 막히는 지점이다.

- `ImagePullBackOff`: `kind load docker-image`를 안 했거나 태그가 다름
- 항상 `cached=False`: Redis 연결 실패. `kubectl logs`의 경고와 `REDIS_HOST` 값 확인
- ConfigMap을 고쳤는데 반영 안 됨: Pod 재시작 필요
- `kubectl get endpoints redis`가 비어 있음: Service selector와 Pod label 불일치

## 출처
- Kubernetes 공식 문서 - Deployment: https://kubernetes.io/docs/concepts/workloads/controllers/deployment/
- Kubernetes 공식 문서 - Service: https://kubernetes.io/docs/concepts/services-networking/service/
- Kubernetes 공식 문서 - ConfigMap: https://kubernetes.io/docs/concepts/configuration/configmap/
- Redis 공식 문서 - Key eviction: https://redis.io/docs/latest/develop/reference/eviction/
- 실습 코드: `members/huiji/week6/`
