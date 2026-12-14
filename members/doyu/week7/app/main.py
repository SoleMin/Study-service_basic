"""7주차: 팀 위키 RAG API 최종본 (k8s 배포용)

6주차에서 달라진 점
- POST /search: LLM 없이 검색만. 클러스터 안 API를 질문셋으로 채점할 때 쓴다 (질문 30개 × LLM 호출 비용 없이)
- 요청 로그: /ask, /search마다 질문, 검색된 청크 ID, 응답 시간을 JSON 한 줄로 stdout에 남긴다 (kubectl logs로 본다)
- 캐시 키에 색인 버전(reindex Job이 쓴 VERSION)을 넣었다. 색인이 바뀌면 옛 답을 자동으로 안 쓴다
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
HYBRID_WEIGHTS = [float(x) for x in os.getenv("HYBRID_WEIGHTS", "0.7,0.3").split(",")]  # 벡터, BM25
LLM_MODEL = os.getenv("LLM_MODEL", "claude-opus-5-5")
CHROMA_DIR = os.getenv("CHROMA_DIR", "/data/index")
REDIS_HOST = os.getenv("REDIS_HOST", "")
CACHE_TTL = int(os.getenv("CACHE_TTL", "3600"))
POD = os.getenv("HOSTNAME", "")

SYSTEM = (
    "너는 스터디 팀 위키 도우미야. <context> 안의 위키 내용만 근거로 한국어로 짧게 답해. "
    "문맥에 답이 없으면 위키에 없다고 말해."
)

state = {"ready": False}


def log(event, **fields):
    print(json.dumps({"event": event, "pod": POD, **fields}, ensure_ascii=False), flush=True)


def make_retriever(store):
    if RETRIEVER == "vector":
        return store.as_retriever(search_kwargs={"k": TOP_K})
    if RETRIEVER == "rerank":
        get_reranker()
        return RerankRetriever(store.as_retriever(search_kwargs={"k": CANDIDATES}), top_n=TOP_K, candidates=CANDIDATES)
    if RETRIEVER == "hybrid":
        # BM25는 색인에 든 청크로 만든다 (API Pod에는 위키 원본이 없다)
        got = store.get(include=["documents", "metadatas"])
        chunks = [Document(page_content=d, metadata=m) for d, m in zip(got["documents"], got["metadatas"])]
        return build_hybrid(store.as_retriever(search_kwargs={"k": 20}), build_bm25(chunks, 20, kiwi_tokens), HYBRID_WEIGHTS)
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
    version_file = Path(CHROMA_DIR) / "VERSION"
    state.update(chunks=n, version=version_file.read_text().strip() if version_file.exists() else "none")
    if n == 0:
        log("not_ready", reason="색인이 비어 있어요. reindex Job을 먼저 실행하세요.")
    else:
        retriever = make_retriever(store)
        retriever.invoke("워밍업")
        state.update(retriever=retriever, ready=True)
    state["claude"] = anthropic.AsyncAnthropic() if os.getenv("ANTHROPIC_API_KEY") else None
    if REDIS_HOST:
        import redis.asyncio as redis

        state["redis"] = redis.Redis(host=REDIS_HOST, port=6379, decode_responses=True)
    state["startup_s"] = round(time.perf_counter() - t0, 1)
    log("startup", chunks=n, index_version=state["version"], retriever=RETRIEVER, startup_s=state["startup_s"])
    yield


app = FastAPI(title="doyu 팀 위키 RAG API", lifespan=lifespan)


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=500)


class Hit(BaseModel):
    id: str
    page: str


class SearchResponse(BaseModel):
    hits: list[Hit]
    retriever: str
    retrieval_ms: float
    pod: str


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
    # liveness: 프로세스가 살아서 응답하면 OK
    return {"status": "ok"}


@app.get("/ready")
def ready():
    # readiness: 색인과 모델이 메모리에 올라와 요청을 받을 수 있을 때만 200
    body = {"ready": state["ready"], "chunks": state.get("chunks"), "index_version": state.get("version"),
            "retriever": RETRIEVER, "llm": state.get("claude") is not None, "cache": bool(REDIS_HOST),
            "startup_s": state.get("startup_s"), "pod": POD}
    if not state["ready"]:
        raise HTTPException(503, body)
    return body


async def retrieve(question):
    if not state["ready"]:
        raise HTTPException(503, "색인이 아직 준비되지 않았어요")
    t0 = time.perf_counter()
    # 검색은 CPU를 쓰는 동기 코드라 스레드풀에서 (async 함수 안에서 그냥 부르면 서버 전체가 멈춤)
    docs = (await run_in_threadpool(state["retriever"].invoke, question))[:TOP_K]
    return docs, (time.perf_counter() - t0) * 1000


@app.post("/search", response_model=SearchResponse)
async def search(req: Question):
    docs, ms = await retrieve(req.question)
    hits = [Hit(id=d.metadata["id"], page=d.metadata["page"]) for d in docs]
    log("search", question=req.question, chunk_ids=[h.id for h in hits], retrieval_ms=round(ms, 1))
    return SearchResponse(hits=hits, retriever=RETRIEVER, retrieval_ms=ms, pod=POD)


def cache_key(question):
    return "ask:" + hashlib.sha1(f"{state['version']}|{RETRIEVER}|{TOP_K}|{LLM_MODEL}|{question}".encode()).hexdigest()


@app.post("/ask", response_model=AskResponse)
async def ask(req: Question):
    start = time.perf_counter()
    r = state.get("redis")
    if r is not None:
        hit = await r.get(cache_key(req.question))
        if hit:
            data = json.loads(hit)
            data.update(cached=True, total_ms=(time.perf_counter() - start) * 1000, pod=POD)
            log("ask", question=req.question, cached=True, sources=data["sources"], total_ms=round(data["total_ms"], 1))
            return AskResponse(**data)

    docs, retrieval_ms = await retrieve(req.question)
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
                      retrieval_ms=retrieval_ms, total_ms=(time.perf_counter() - start) * 1000, pod=POD)
    log("ask", question=req.question, cached=False, chunk_ids=[d.metadata["id"] for d in docs], sources=sources,
        retrieval_ms=round(retrieval_ms, 1), total_ms=round(out.total_ms, 1))
    if r is not None and answer is not None:
        await r.set(cache_key(req.question), out.model_dump_json(include={"answer", "sources", "retriever", "retrieval_ms"}), ex=CACHE_TTL)
    return out
