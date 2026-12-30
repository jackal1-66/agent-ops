"""A stand-in for all three llama.cpp servers, with fixed answers and without a model.

CI deploys it instead of the real ones, so that it tests the deployment and not the models.
It needs only the standard library: python fake_model_server.py [port]
"""

import json
import math
import os
import re
import sys
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

SIZE = 1024
STATEMENT = "This is the fixed answer of the fake model."


def words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def embedding(text: str) -> list[float]:
    """Counts words: texts with common words get similar vectors."""
    vector = [0.0] * SIZE
    for word in words(text) or ["empty"]:
        vector[zlib.crc32(word.encode()) % SIZE] += 1
    norm = math.sqrt(sum(x * x for x in vector))
    return [x / norm for x in vector]


def relevance(query: str, passage: str) -> float:
    wanted = set(words(query))
    return 6 * len(wanted & set(words(passage))) / max(1, len(wanted)) - 3


def completion(body: dict[str, Any]) -> dict[str, Any]:
    """The same statement for every question. Its quote is the beginning of the first passage,
    so that it passes the check of the citations."""
    if body["response_format"]["json_schema"]["name"] == "SupportCheck":
        return {"verdict": "full"}
    prompt = body["messages"][-1]["content"]
    passage = re.search(r"^\[1\] [^\n]*\n(.+?)(?=\n\n\[2\] |\n\nQuestion: )", prompt, re.S | re.M)
    if passage is None:
        return {"found": False, "statements": []}
    quote = passage[1][:120]
    return {
        "found": True,
        "statements": [{"text": STATEMENT, "citations": [{"passage": 1, "quote": quote}]}],
    }


def reply(path: str, body: dict[str, Any]) -> dict[str, Any] | None:
    if path == "/v1/embeddings":
        texts = enumerate(body["input"])
        return {"data": [{"index": i, "embedding": embedding(text)} for i, text in texts]}
    if path == "/v1/rerank":
        scores = ((i, relevance(body["query"], text)) for i, text in enumerate(body["documents"]))
        return {"results": [{"index": i, "relevance_score": score} for i, score in scores]}
    if path == "/v1/chat/completions":
        content = json.dumps(completion(body))
        return {"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}
    return None


class Handler(BaseHTTPRequestHandler):
    # Keeps connections open if the client wants that, as llama.cpp does.
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:
        self._send(200 if self.path == "/health" else 404, {"status": "ok"})

    def do_POST(self) -> None:
        key = os.environ.get("LLAMA_API_KEY")
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if key and self.headers.get("Authorization") != f"Bearer {key}":
            self._send(401, {"error": "wrong key"})
        elif (answer := reply(self.path, body)) is None:
            self._send(404, {"error": "unknown path"})
        else:
            self._send(200, answer)

    def _send(self, status: int, body: dict[str, Any]) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: Any) -> None:
        pass


def make_server(port: int, host: str = "127.0.0.1") -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), Handler)


if __name__ == "__main__":
    make_server(int(sys.argv[1]) if len(sys.argv) > 1 else 8080, "0.0.0.0").serve_forever()  # noqa: S104
