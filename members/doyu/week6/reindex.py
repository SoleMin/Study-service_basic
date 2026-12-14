"""6주차: 위키를 벡터 DB(Chroma)에 다시 적재하는 스크립트. k8s Job으로 돌린다.

바뀐 청크만 다시 임베딩한다. CPU만 있는 kind 노드에서는 청크 하나에 1~3초가 걸려서,
위키 한 페이지를 고칠 때마다 전부 다시 임베딩하면 10분이 넘는다.

- 청크 ID(페이지이름-번호)와 내용 해시를 같이 저장해 두고
- 새로 생긴 청크, 내용이 바뀐 청크만 임베딩하고, 사라진 청크는 지운다
- 임베딩 모델과 리랭커 모델을 PVC(HF_HOME)에 미리 받아 둬서 API Pod는 받지 않고 바로 뜬다
"""
import hashlib
import json
import os
import time

from langchain_chroma import Chroma

from hybrid import get_embeddings, load_chunks

DOCS_DIR = os.getenv("DOCS_DIR", "/wiki")
CHROMA_DIR = os.getenv("CHROMA_DIR", "/data/index")
CHUNK_SIZE = int(os.getenv("CHUNK_SIZE", "500"))
CHUNK_OVERLAP = int(os.getenv("CHUNK_OVERLAP", "50"))
PRELOAD_RERANKER = os.getenv("PRELOAD_RERANKER", "true") == "true"


def content_hash(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def main():
    t0 = time.perf_counter()
    pages, chunks = load_chunks(DOCS_DIR, CHUNK_SIZE, CHUNK_OVERLAP)
    for c in chunks:
        c.metadata["hash"] = content_hash(c.page_content)
        c.metadata.pop("source", None)  # 컨테이너 안 경로라 의미 없음

    store = Chroma(
        collection_name="wiki",
        embedding_function=get_embeddings(),  # 처음이면 여기서 bge-m3를 HF_HOME(PVC)에 받는다
        persist_directory=CHROMA_DIR,
        collection_metadata={"hnsw:space": "cosine"},
    )
    t_model = time.perf_counter()

    got = store.get(include=["metadatas"])
    existing = {i: (m or {}).get("hash") for i, m in zip(got["ids"], got["metadatas"])}
    want = {c.metadata["id"]: c for c in chunks}

    removed = [i for i in existing if i not in want]
    changed = [c for i, c in want.items() if i in existing and existing[i] != c.metadata["hash"]]
    added = [c for i, c in want.items() if i not in existing]

    if removed or changed:
        store.delete(ids=removed + [c.metadata["id"] for c in changed])
    todo = changed + added
    if todo:
        store.add_documents(todo, ids=[c.metadata["id"] for c in todo])
    t_embed = time.perf_counter()

    if PRELOAD_RERANKER:
        from hybrid import get_reranker

        get_reranker()  # 리랭커도 PVC에 받아 둔다
    t_end = time.perf_counter()

    print(json.dumps({
        "pages": len(pages),
        "chunks": len(chunks),
        "added": len(added),
        "changed": len(changed),
        "removed": len(removed),
        "unchanged": len(chunks) - len(todo),
        "model_load_s": round(t_model - t0, 1),
        "embed_s": round(t_embed - t_model, 1),
        "reranker_s": round(t_end - t_embed, 1),
        "total_s": round(t_end - t0, 1),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
