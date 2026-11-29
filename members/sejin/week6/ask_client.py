"""클러스터의 /ask 를 부르는 작은 클라이언트 (port-forward 8080 -> rag-api:80 상태에서)
사용: python ask_client.py "질문"            -> 답, 출처, 서버 측 시간, 왕복 시간
      python ask_client.py --file questions-k8s.jsonl  -> 질문 5개를 차례로, 정답 페이지가 출처에 있는지 표시
"""
import json
import sys
import time
import urllib.request

URL = "http://127.0.0.1:8080/ask"     # localhost 대신 127.0.0.1 (4주차: IPv6 먼저 시도해 2초 지연)


def ask(question):
    body = json.dumps({"question": question}).encode("utf-8")
    req = urllib.request.Request(URL, data=body, headers={"Content-Type": "application/json"})
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=120) as r:
        out = json.loads(r.read().decode("utf-8"))
    out["wall"] = round(time.perf_counter() - t0, 2)
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1] == "--file":
        for line in open(sys.argv[2], encoding="utf-8"):
            q = json.loads(line)
            out = ask(q["question"])
            hit = any(p in out["sources"] for p in q["answer_pages"])
            print(f'{q["id"]} {"O" if hit else "X"} {out["wall"]}초 출처={out["sources"]}')
    else:
        out = ask(" ".join(sys.argv[1:]))
        print(out["answer"])
        print("출처:", out["sources"], "| 서버", out["seconds"], "초 | 왕복", out["wall"], "초")
