"""6주차 재적재: 위키 -> 청크 -> 임베딩 -> Chroma 를 처음부터 다시 만든다. k8s Job이 실행한다.
4주차 app/rag.py 의 함수를 그대로 불러 쓴다 (청크 규칙, 컬렉션 이름, 저장 경로가 API와 같아야 하니까).
"""
import time

from langchain_chroma import Chroma
from langchain_huggingface import HuggingFaceEmbeddings

from app.rag import BASE_DIR, CHUNK_SIZE, WIKI_DIR, get_vectordb

t0 = time.perf_counter()
embeddings = HuggingFaceEmbeddings(model_name="BAAI/bge-m3",
                                   encode_kwargs={"normalize_embeddings": True})   # 캐시에 없으면 여기서 다운로드
print(f"[1] 모델 준비 {time.perf_counter() - t0:.1f}초", flush=True)

old = Chroma(collection_name=f"team_wiki_{CHUNK_SIZE}", embedding_function=embeddings,
             persist_directory=str(BASE_DIR / "chroma_db"))
print(f"[2] 기존 청크 {old._collection.count()}개 -> 컬렉션 삭제", flush=True)
old.delete_collection()

t1 = time.perf_counter()
db = get_vectordb(embeddings)          # 비어 있으니 WIKI_DIR 를 읽어 새로 채운다 (4주차 함수)
print(f"[3] {WIKI_DIR} -> 청크 {db._collection.count()}개 저장 {time.perf_counter() - t1:.1f}초", flush=True)
