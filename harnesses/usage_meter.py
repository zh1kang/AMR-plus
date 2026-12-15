"""A local pass-through proxy that records the token usage of every model request sent through it.

Some harnesses make model requests that their own output does not report: Prime Agent's REPL sub-agents
(`rlm.spawn`) run in the same process tree but their usage is in neither its JSON output nor its session file. The
adapter points the harness at this proxy instead of the gateway, so each request is forwarded unchanged (headers,
key and body included) and the usage in the gateway's reply is recorded. The key is only forwarded, never stored.

OpenAI-compatible replies only: a JSON body with `usage`, or a server-sent-event stream whose chunks carry `usage`
(`stream_options.include_usage`).

A reply that says the gateway is busy (RETRY_STATUSES) is sent again after a delay, because some harnesses end the run
on the first such reply. The record lists the statuses that were retried.
"""

import http.client
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

HOP_HEADERS = {"host", "connection", "keep-alive", "transfer-encoding", "content-length", "accept-encoding",
               "proxy-connection", "te", "trailer", "upgrade"}
UPSTREAM_TIMEOUT = 1800
RETRY_STATUSES = {429, 502, 503, 504}
RETRY_DELAYS = (5, 15, 30, 60, 120, 240, 300, 300, 300, 300)


class UsageMeter:
    """`with UsageMeter(upstream) as meter:` serves on `meter.base_url` (same path as the upstream URL) until exit.
    `meter.requests` holds one record per forwarded request."""

    def __init__(self, upstream, retry_delays=RETRY_DELAYS):
        self.retry_delays = retry_delays
        parts = urlsplit(upstream)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            raise ValueError(f"not an http(s) URL: {upstream}")
        self.scheme, self.host, self.port = parts.scheme, parts.hostname, parts.port
        self.path = parts.path.rstrip("/")
        self.requests, self.lock, self.server = [], threading.Lock(), None

    def __enter__(self):
        meter = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                meter.forward(self)

            def do_GET(self):
                meter.forward(self)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None

    @property
    def base_url(self):
        return f"http://127.0.0.1:{self.server.server_address[1]}{self.path}"

    def connection(self):
        kind = http.client.HTTPSConnection if self.scheme == "https" else http.client.HTTPConnection
        return kind(self.host, self.port, timeout=UPSTREAM_TIMEOUT)

    def forward(self, handler):
        body = handler.rfile.read(int(handler.headers.get("Content-Length") or 0))
        headers = {k: v for k, v in handler.headers.items() if k.lower() not in HOP_HEADERS}
        headers["Accept-Encoding"] = "identity"
        record = {"path": handler.path, "status": None, "usage": None, "model": None}
        try:
            record["model"] = json.loads(body).get("model") if body else None
        except ValueError:
            pass
        upstream = None
        try:
            for delay in (*self.retry_delays, None):
                upstream = self.connection()
                upstream.request(handler.command, handler.path, body=body, headers=headers)
                reply = upstream.getresponse()
                if reply.status not in RETRY_STATUSES or delay is None:
                    break
                record.setdefault("retried", []).append(reply.status)
                upstream.close()
                time.sleep(delay)
            record["status"] = reply.status
            handler.send_response(reply.status)
            for key, value in reply.getheaders():
                if key.lower() not in HOP_HEADERS:
                    handler.send_header(key, value)
            handler.send_header("Connection", "close")
            handler.end_headers()
            streaming = "text/event-stream" in (reply.getheader("Content-Type") or "")
            buffer, whole = b"", []
            while True:
                chunk = reply.read1(65536) if hasattr(reply, "read1") else reply.read(65536)
                if not chunk:
                    break
                handler.wfile.write(chunk)
                handler.wfile.flush()
                if streaming:
                    buffer += chunk
                    *lines, buffer = buffer.split(b"\n")
                    for line in lines:
                        self.scan(line, record)
                else:
                    whole.append(chunk)
            if streaming:
                self.scan(buffer, record)
            else:
                self.scan(b"data: " + b"".join(whole), record)
        except (OSError, http.client.HTTPException) as exc:
            record["error"] = f"{type(exc).__name__}: {exc}"
            if record["status"] is None:
                try:
                    handler.send_error(502, "upstream request failed")
                except OSError:
                    pass
        finally:
            if upstream:
                upstream.close()
            with self.lock:
                self.requests.append(record)

    @staticmethod
    def scan(line, record):
        line = line.strip()
        if not line.startswith(b"data:"):
            return
        try:
            event = json.loads(line[5:].strip())
        except ValueError:
            return
        if isinstance(event, dict) and isinstance(event.get("usage"), dict):
            record["usage"] = event["usage"]
            record["model"] = event.get("model") or record["model"]

    def totals(self):
        """The recorded requests as worker-protocol usage, plus reasoning tokens and the models the gateway named.
        Prompt tokens include cache reads (OpenAI semantics), so cache reads are taken out of the input."""
        usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0,
                 "requests": 0, "requests_without_usage": 0}
        reasoning, models = 0, set()
        with self.lock:
            records = list(self.requests)
        for record in records:
            if not record["path"].rstrip("/").endswith("/chat/completions"):
                continue
            usage["requests"] += 1
            reported = record["usage"]
            if not reported:
                usage["requests_without_usage"] += 1
                continue
            cached = (reported.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
            usage["input_tokens"] += max((reported.get("prompt_tokens") or 0) - cached, 0)
            usage["cache_read_tokens"] += cached
            usage["output_tokens"] += reported.get("completion_tokens") or 0
            reasoning += (reported.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
            if record["model"]:
                models.add(record["model"])
        return usage, reasoning, sorted(models)
