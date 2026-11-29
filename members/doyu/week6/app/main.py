"""6주차: 4주차 /ask를 k8s에 올리기 위한 버전

4주차와 달라진 점
- 색인을 만들지 않는다. reindex Job이 PVC에 만들어 둔 색인을 읽기만 한다 (BM25도 색인에 든 청크로 만든다)
- 설정은 환경변수(ConfigMap), API 키도 환경변수(Secret)로 받는다. 코드와 이미지에는 둘 다 없다
- /health(살아 있나, liveness)와 /ready(요청 받을 준비가 됐나, readiness)를 나눴다
- REDIS_HOST가 있으면 같은 질문의 답을 Redis에 캐시한다 (2주차 캐시 재사용)
"""
import hashlib
import json
import os
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

import anthropic
from fastapi import FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from langchain_chroma import Chroma
from langchain_core.documents import Document
from pydantic import BaseModel, Field

sys.path.append(str(Path(__file__).resolve().parents[1]))
from hybrid import RerankRetriever, build_bm25, build_hybrid, get_embeddings, get_reranker, kiwi_tokens  # noqa: E402

# ── ConfigMap에서 오는 설정 ─────────────────────
RETRIEVER = os.getenv("RETRIEVER", "vector")  # vector | hybrid | rerank
TOP_K = int(os.getenv("TOP_K", "5"))
CANDIDATES = int(os.getenv("CANDIDATES", "10"))
LLM_MODEL = os.getenv("LLM_MODEL", "claude-opus-5-5")
CHROMA_DIR = os.getenv("CHROMA_DIR", "/data/index")
REDIS_HOST = os.getenv("REDIS_HOST", "")
CACHE_TTL = int(os.getenv("CACHE_TTL", "3600"))

SYSTEM = (
    "너는 스터디 팀 위키 도우미야. <context> 안의 위키 내용만 근거로 한국어로 짧게 답해. "
    "문맥에 답이 없으면 위키에 없다고 말해."
)

state = {"ready": False}


def make_retriever(store):
    if RETRIEVER == "vector":
        return store.as_retriever(search_kwargs={"k": TOP_K})
    if RETRIEVER == "rerank":
        get_reranker()
        return RerankRetriever(store.as_retriever(search_kwargs={"k": CANDIDATES}), top_n=TOP_K, candidates=CANDIDATES)
    if RETRIEVER == "hybrid":
        got = store.get(include=["documents", "metadatas"])
        chunks = [Document(page_content=d, metadata=m) for d, m in zip(got["documents"], got["metadatas"])]
        return build_hybrid(store.as_retriever(search_kwargs={"k": 20}), build_bm25(chunks, 20, kiwi_tokens), [0.7, 0.3])
    raise ValueError(f"RETRIEVER는 vector, hybrid, rerank 중 하나여야 해요: {RETRIEVER}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    t0 = time.perf_counter()
    store = Chroma(
        collection_name="wiki",
        embedding_function=get_embeddings(),
        persist_directory=CHROMA_DIR,
        collection_metadata={"hnsw:space": "cosine"},
    )
    n = store._collection.count()
    state["chunks"] = n
    if n == 0:
        # 색인이 비었으면 죽지 않고 떠 있되 readiness만 실패시킨다 → Service가 요청을 보내지 않는다
        print("색인이 비어 있어요. reindex Job을 먼저 실행하세요.", flush=True)
    else:
        retriever = make_retriever(store)
        retriever.invoke("워밍업")
        state.update(retriever=retriever, ready=True)
    state["claude"] = anthropic.AsyncAnthropic() if os.getenv("ANTHROPIC_API_KEY") else None
    if REDIS_HOST:
        import redis.asyncio as redis

        state["redis"] = redis.Redis(host=REDIS_HOST, port=6379, decode_responses=True)
    state["startup_s"] = round(time.perf_counter() - t0, 1)
    print(f"준비 완료: chunks={n}, retriever={RETRIEVER}, {state['startup_s']}초", flush=True)
    yield


app = FastAPI(title="doyu week6 /ask", lifespan=lifespan)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=500)


class AskResponse(BaseModel):
    answer: str | None
    sources: list[str]
    retriever: str
    cached: bool
    retrieval_ms: float
    total_ms: float
    pod: str


@app.get("/health")
def health():
    # liveness: 프로세스가 살아서 응답하면 OK. 색인이 없다고 여기서 실패하면 k8s가 Pod를 계속 재시작한다
    return {"status": "ok"}


@app.get("/ready")
def ready():
    # readiness: 색인과 모델이 메모리에 올라와 요청을 받을 수 있을 때만 200
    body = {"ready": state["ready"], "chunks": state.get("chunks"), "retriever": RETRIEVER,
            "llm": state.get("claude") is not None, "cache": bool(REDIS_HOST), "startup_s": state.get("startup_s")}
    if not state["ready"]:
        raise HTTPException(503, body)
    return body


def cache_key(question):
    return "ask:" + hashlib.sha1(f"{RETRIEVER}|{TOP_K}|{LLM_MODEL}|{question}".encode()).hexdigest()


@app.post("/ask", response_model=AskResponse)
async def ask(req: AskRequest):
    if not state["ready"]:
        raise HTTPException(503, "색인이 아직 준비되지 않았어요")
    start = time.perf_counter()
    pod = os.getenv("HOSTNAME", "")

    r = state.get("redis")
    if r is not None:
        hit = await r.get(cache_key(req.question))
        if hit:
            data = json.loads(hit)
            data.update(cached=True, total_ms=(time.perf_counter() - start) * 1000, pod=pod)
            return AskResponse(**data)

    docs = await run_in_threadpool(state["retriever"].invoke, req.question)
    docs = docs[:TOP_K]
    retrieval_ms = (time.perf_counter() - start) * 1000
    sources = list(dict.fromkeys(d.metadata["page"] for d in docs))

    answer = None
    if state["claude"] is not None:
        context = "\n\n".join(f"[{d.metadata['page']}]\n{d.page_content}" for d in docs)
        try:
            resp = await state["claude"].beta.messages.create(
                model=LLM_MODEL,
                max_tokens=16000,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                system=SYSTEM,
                messages=[{"role": "user", "content": f"<context>\n{context}\n</context>\n\n질문: {req.question}"}],
            )
        except anthropic.APIStatusError as e:
            raise HTTPException(502, f"LLM 호출 실패: {e.status_code}")
        except anthropic.APIConnectionError:
            raise HTTPException(502, "LLM 연결 실패")
        answer = "(답변이 거절됐어요)" if resp.stop_reason == "refusal" else "".join(b.text for b in resp.content if b.type == "text")

    out = AskResponse(answer=answer, sources=sources, retriever=RETRIEVER, cached=False,
                      retrieval_ms=retrieval_ms, total_ms=(time.perf_counter() - start) * 1000, pod=pod)
    if r is not None and answer is not None:
        await r.set(cache_key(req.question), out.model_dump_json(include={"answer", "sources", "retriever", "retrieval_ms"}), ex=CACHE_TTL)
    return out
