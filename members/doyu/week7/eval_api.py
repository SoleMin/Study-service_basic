"""클러스터에 배포된 API를 팀 질문셋으로 채점한다 (LLM 호출 없이 POST /search만 사용)

채점 규칙은 팀 team/eval/evaluate.py와 같다
- 검색된 청크를 페이지 이름으로 바꾸고, 같은 페이지는 처음 것만 남겨 순위를 매긴다
- answer_pages 중 하나라도 상위 k 안에 있으면 Recall 1, MRR은 처음 나온 순위의 역수

사용법
    kubectl -n rag port-forward svc/rag-api 8000:8000
    python week7/eval_api.py --questions ../Study-service_basic/team/eval/questions.jsonl
"""
import argparse
import json
import time
import urllib.request


def search(url, question):
    req = urllib.request.Request(f"{url}/search", data=json.dumps({"question": question}).encode(),
                                 headers={"content-type": "application/json"})
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=120) as r:
        body = json.load(r)
    return body, (time.perf_counter() - t0) * 1000


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://localhost:8000")
    p.add_argument("--questions", required=True)
    p.add_argument("--k", type=int, default=5)
    p.add_argument("--show-misses", action="store_true")
    p.add_argument("--save")
    a = p.parse_args()

    questions = [json.loads(l) for l in open(a.questions, encoding="utf-8") if l.strip()]
    rows, recall, mrr, ms, client_ms, pods = [], 0, 0.0, [], [], {}
    for q in questions:
        body, rtt = search(a.url, q["question"])
        pages = list(dict.fromkeys(h["page"] for h in body["hits"][: a.k]))
        rank = next((i + 1 for i, pg in enumerate(pages) if pg in q["answer_pages"]), None)
        recall += rank is not None
        mrr += 1 / rank if rank else 0
        ms.append(body["retrieval_ms"])
        client_ms.append(rtt)
        pods[body["pod"]] = pods.get(body["pod"], 0) + 1
        rows.append({"id": q["id"], "rank": rank, "pages": pages})

    n = len(questions)
    result = {
        "retriever": body["retriever"], "questions": n,
        f"recall@{a.k}": round(recall / n, 3), f"mrr@{a.k}": round(mrr / n, 3),
        "avg_retrieval_ms": round(sum(ms) / n, 1), "avg_roundtrip_ms": round(sum(client_ms) / n, 1),
        "pods": pods,
    }
    print(json.dumps(result, ensure_ascii=False))
    if a.show_misses:
        for r, q in zip(rows, questions):
            if r["rank"] != 1:
                print(f"- {r['id']} 순위 {r['rank'] or '없음'} | {q['question']}\n    정답 {q['answer_pages']}  검색 {r['pages']}")
    if a.save:
        json.dump({"result": result, "rows": rows}, open(a.save, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
