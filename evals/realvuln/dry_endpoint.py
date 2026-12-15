#!/usr/bin/env python3
"""A loopback Chat Completions endpoint that makes no model call, for a dry run of a scan.

It saves the body of every request under --log and answers by the kind of the request:
  reduce            accepts every finding of the group
  feedback-planner  the plan in --plan-file, or an empty plan
  feedback-worker   no finding
  other             HTTP 400, so that a Map worker or a first-pass planner request ends the scan and stays visible

A dry run shows which requests a command would send, and their exact text, at no cost.

    python3 evals/realvuln/dry_endpoint.py --log DIR [--port PORT] [--plan-file FILE]
"""

import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REDUCE_MARK = "\nInput findings: "
PLANNER_MARK = "You plan a refinement pass"
WORKER_MARK = "You are a security investigator answering ONE targeted question"
EMPTY_PLAN = '{"investigations": []}'
NO_FINDING = '{"findings": [], "dispositions": [{"candidate": 1, "status": "investigated"}]}'


def text_of(message):
    content = message.get("content")
    if isinstance(content, list):
        return "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return content or ""


def kind_of(body):
    """The kind of a request, from the first user message that states the task of the worker."""
    for message in body.get("messages", []):
        text = text_of(message)
        if REDUCE_MARK in text:
            return "reduce"
        if text.startswith(PLANNER_MARK):
            return "feedback-planner"
        if text.startswith(WORKER_MARK):
            return "feedback-worker"
    return "other"


def reduce_input(body):
    """The findings of a reducer request."""
    for message in body.get("messages", []):
        text = text_of(message)
        if REDUCE_MARK in text:
            return json.loads(text[text.index(REDUCE_MARK) + len(REDUCE_MARK):])
    return []


def answer(body, plan):
    kind = kind_of(body)
    if kind == "reduce":
        return kind, json.dumps({"accepted": [finding["id"] for finding in reduce_input(body)], "rejections": {},
                                 "priorities": {}})
    if kind == "feedback-planner":
        return kind, plan
    if kind == "feedback-worker":
        return kind, NO_FINDING
    return kind, None


def events(text, prompt_chars):
    """The stream of one complete answer with its usage."""
    chunk = {"choices": [{"delta": {"content": text}, "finish_reason": "stop"}]}
    usage = {"choices": [], "usage": {"prompt_tokens": prompt_chars // 4, "completion_tokens": len(text) // 4}}
    return f"data: {json.dumps(chunk)}\n\ndata: {json.dumps(usage)}\n\ndata: [DONE]\n\n".encode()


def handler(log, plan):
    lock, count = threading.Lock(), [0]

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            body = json.loads(raw)
            kind, text = answer(body, plan)
            with lock:
                count[0] += 1
                index = count[0]
            (log / f"request-{index:05d}.json").write_text(json.dumps({"kind": kind, "body": body}, indent=1))
            if text is None:
                payload = json.dumps({"error": {"message": "the dry endpoint does not answer this kind of request"}})
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
            else:
                payload = events(text, len(raw))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
            payload = payload if isinstance(payload, bytes) else payload.encode()
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_):
            pass

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--log", type=Path, required=True, help="directory for the request bodies")
    parser.add_argument("--port", type=int, default=0, help="loopback port (default: a free one)")
    parser.add_argument("--plan-file", type=Path, help="the answer to a feedback planner request")
    args = parser.parse_args()
    args.log.mkdir(parents=True, exist_ok=True)
    plan = args.plan_file.read_text() if args.plan_file else EMPTY_PLAN
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler(args.log, plan))
    print(f"http://127.0.0.1:{server.server_address[1]}/v1", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
