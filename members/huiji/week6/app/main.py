import json
import os
import socket
import time

from fastapi import FastAPI, HTTPException
from google.genai import errors
from pydantic import BaseModel, Field

import cache
from rag import MODEL, RagUnavailable, answer_question, llm

app = FastAPI(title="Week6 RAG API")


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class ChatResponse(BaseModel):
    answer: str
    cached: bool
    elapsed_ms: int


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class AskResponse(BaseModel):
    answer: str
    sources: list[str]
    cached: bool
    elapsed_ms: int


def _ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)


@app.get("/")
def root():
    # 어느 Pod가 응답했는지 보여 주기 위해 호스트명(= Pod 이름)을 같이 반환
    return {"message": "hello from k8s", "pod": socket.gethostname()}


@app.get("/health")
def health():
    # Redis가 죽어도 API는 정상이므로 Redis 상태는 확인하지 않는다 (fail-open)
    return {"status": "ok"}


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest):
    start = time.perf_counter()
    key = cache.make_key("chat", req.message)

    hit = await cache.get(key)
    if hit is not None:
        return ChatResponse(answer=hit, cached=True, elapsed_ms=_ms(start))

    try:
        resp = await llm.aio.models.generate_content(model=MODEL, contents=req.message)
    except errors.APIError as e:
        raise HTTPException(status_code=502, detail=f"LLM 호출 실패: {e.code}")

    answer = resp.text or ""
    await cache.set(key, answer)
    return ChatResponse(answer=answer, cached=False, elapsed_ms=_ms(start))


@app.post("/ask", response_model=AskResponse)
async def ask(req: AskRequest):
    start = time.perf_counter()
    key = cache.make_key("ask", req.question)

    hit = await cache.get(key)
    if hit is not None:
        data = json.loads(hit)
        return AskResponse(**data, cached=True, elapsed_ms=_ms(start))

    try:
        data = await answer_question(req.question)   # {"answer", "sources"}
    except RagUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e))
    except errors.APIError as e:
        raise HTTPException(status_code=502, detail=f"LLM 호출 실패: {e.code}")

    await cache.set(key, json.dumps(data, ensure_ascii=False))
    return AskResponse(**data, cached=False, elapsed_ms=_ms(start))
