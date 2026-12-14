"""팀 위키를 읽어 Chroma를 다시 채우고, 옛 답변 캐시를 지운다 (k8s Job에서 실행)"""
import os
from pathlib import Path

import chromadb
import redis
from langchain_text_splitters import RecursiveCharacterTextSplitter
from sentence_transformers import SentenceTransformer

WIKI_DIR = Path(os.getenv("WIKI_DIR", "/repo/team/wiki"))
SKIP = {"index.md", "_template.md", "README.md"}


def load_chunks():
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=int(os.getenv("CHUNK_SIZE", "500")),
        chunk_overlap=int(os.getenv("CHUNK_OVERLAP", "50")),
    )
    chunks = []
    for path in sorted(WIKI_DIR.glob("*.md")):
        if path.name in SKIP:
            continue
        text = "\n".join(
            line for line in path.read_text(encoding="utf-8").splitlines()
            if not line.startswith("<!-- merge_wiki.py")
        )
        for i, chunk in enumerate(splitter.split_text(text)):
            chunks.append((f"{path.stem}-{i}", chunk, path.stem))  # 팀 evaluate.py와 같은 ID
    return chunks


def main():
    chunks = load_chunks()
    if not chunks:   # 잘못된 경로로 DB를 비우지 않도록 중단
        raise SystemExit(f"{WIKI_DIR}에서 문서를 찾지 못함")
    ids, texts, pages = map(list, zip(*chunks))
    print(f"페이지 {len(set(pages))}개, 청크 {len(ids)}개", flush=True)

    embedder = SentenceTransformer(os.getenv("EMBED_MODEL", "BAAI/bge-m3"))
    vectors = embedder.encode(
        texts, normalize_embeddings=True, batch_size=8, show_progress_bar=True
    ).tolist()

    client = chromadb.HttpClient(
        host=os.getenv("CHROMA_HOST", "chroma"),
        port=int(os.getenv("CHROMA_PORT", "8000")),
    )
    col = client.get_or_create_collection(
        os.getenv("COLLECTION", "team_wiki"),
        metadata={"hnsw:space": "cosine"},
        embedding_function=None,
    )
    # 먼저 덮어쓰고, 사라진 청크만 지운다 (DB가 비는 순간이 없음)
    col.upsert(ids=ids, documents=texts, embeddings=vectors,
               metadatas=[{"page": p} for p in pages])
    stale = list(set(col.get(include=[])["ids"]) - set(ids))
    if stale:
        col.delete(ids=stale)
    print(f"적재 완료: {col.count()}개 (삭제 {len(stale)}개)")

    try:
        r = redis.Redis(host=os.getenv("REDIS_HOST", "redis"),
                        port=int(os.getenv("REDIS_PORT", "6379")))
        keys = list(r.scan_iter("ask:*"))
        if keys:
            r.delete(*keys)
        print(f"캐시 삭제: {len(keys)}개")
    except redis.RedisError as e:
        print(f"캐시 삭제 실패(TTL이 지나면 사라짐): {e}")


if __name__ == "__main__":
    main()
