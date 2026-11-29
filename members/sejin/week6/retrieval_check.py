"""검색만 따로 확인 (LLM 호출 없음). Pod 안에서 실행:
kubectl exec -i deploy/rag-api -- python - < retrieval_check.py
질문 5개마다 상위 5개 청크의 페이지 순서와 정답 순위를 출력한다.
"""
import json
import sys

from langchain_huggingface import HuggingFaceEmbeddings

from app.rag import TOP_K, get_vectordb

QUESTIONS = [
    ("q31", "Pod 하나를 강제로 지웠을 때 쿠버네티스와 compose는 각각 어떻게 반응해?", ["5-k8s-desired-state_sejin"]),
    ("q32", "명령으로 레플리카 수를 바꿔 놓고 원래 YAML을 다시 적용하면 어떻게 돼?", ["5-k8s-desired-state_sejin"]),
    ("q33", "윈도우에서 클러스터와 파일의 차이를 비교하는 명령이 실행 파일을 못 찾는다고 나오면 어떻게 해?", ["5-k8s-desired-state_sejin"]),
    ("q34", "API 키를 Secret에 넣으면 클러스터 안에서 암호화되어 보호돼?", ["k8s-configmap-secret-pvc_doyu"]),
    ("q35", "볼륨 요청을 만들었는데 상태가 계속 대기 중으로 남아 있어. 고장일까?", ["k8s-configmap-secret-pvc_doyu"]),
]

sys.stdout.reconfigure(encoding="utf-8")
db = get_vectordb(HuggingFaceEmbeddings(model_name="BAAI/bge-m3",
                                        encode_kwargs={"normalize_embeddings": True}))
for qid, q, answers in QUESTIONS:
    pages = list(dict.fromkeys(d.metadata["page"] for d in db.similarity_search(q, k=TOP_K)))
    rank = next((i + 1 for i, p in enumerate(pages) if p in answers), None)
    print(json.dumps({"id": qid, "rank": rank, "pages": pages}, ensure_ascii=False))
