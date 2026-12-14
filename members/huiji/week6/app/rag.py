import asyncio
import os

import chromadb
from google import genai
from sentence_transformers import CrossEncoder, SentenceTransformer

MODEL = os.getenv("LLM_MODEL", "gemini-2.5-flash")
TOP_K = int(os.getenv("TOP_K", "5"))
CANDIDATE_K = int(os.getenv("CANDIDATE_K", "15"))
RERANK = os.getenv("RERANK", "false").lower() == "true"
COLLECTION = os.getenv("COLLECTION", "team_wiki")

llm = genai.Client()

# 모델은 시작할 때 한 번만 로드한다. 파일은 HF_HOME(PVC)에 캐시된다.
embedder = SentenceTransformer(os.getenv("EMBED_MODEL", "BAAI/bge-m3"))
reranker = (
    CrossEncoder(os.getenv("RERANK_MODEL", "BAAI/bge-reranker-v2-m3"), max_length=512)
    if RERANK
    else None
)


class RagUnavailable(Exception):
    """벡터 DB에 접속할 수 없거나 아직 적재 전"""


def _collection():
    client = chromadb.HttpClient(
        host=os.getenv("CHROMA_HOST", "chroma"),
        port=int(os.getenv("CHROMA_PORT", "8000")),
    )
    return client.get_collection(COLLECTION, embedding_function=None)


def retrieve(question: str) -> list[dict]:
    vector = embedder.encode([question], normalize_embeddings=True).tolist()
    try:
        result = _collection().query(
            query_embeddings=vector,
            n_results=CANDIDATE_K if RERANK else TOP_K,
            include=["documents", "metadatas"],
        )
    except Exception as e:
        raise RagUnavailable(f"벡터 DB 검색 실패: {e}") from e

    docs = [
        {"page": meta["page"], "text": text}
        for text, meta in zip(result["documents"][0], result["metadatas"][0])
    ]
    if not docs:
        raise RagUnavailable("벡터 DB가 비어 있음. reindex Job을 먼저 실행하세요")

    if reranker:
        scores = reranker.predict([(question, d["text"]) for d in docs])
        ranked = sorted(zip(docs, scores), key=lambda x: x[1], reverse=True)
        docs = [d for d, _ in ranked]
    return docs[:TOP_K]


async def answer_question(question: str) -> dict:
    # 임베딩은 CPU를 오래 쓰므로 스레드에서 실행 (/health가 막히지 않게)
    docs = await asyncio.to_thread(retrieve, question)
    context = "\n\n".join(f"({d['page']})\n{d['text']}" for d in docs)
    prompt = (
        "아래 문서만 근거로 질문에 답하세요. 문서에 없으면 모른다고 답하세요.\n\n"
        f"[문서]\n{context}\n\n[질문]\n{question}"
    )
    resp = await llm.aio.models.generate_content(model=MODEL, contents=prompt)
    sources = list(dict.fromkeys(d["page"] for d in docs))   # 순서 유지 중복 제거
    return {"answer": resp.text or "", "sources": sources}
