#!/usr/bin/env python3
"""Mock Prometheus HTTP API for the ABS-agent demo (stdlib only).

Serves /api/v1/query and /api/v1/query_range with canned series for the `shop/checkout`
OOM incident: memory climbs to the 256Mi limit, then the container restarts.

    python3 examples/demo/mock_prometheus.py --port 9099
"""

from __future__ import annotations

import argparse
import json
import math
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

LIMIT = 256 * 1024 * 1024
POD = {"namespace": "shop", "pod": "checkout-7d9f8b6c4-x2x9k", "container": "checkout"}


def value_at(query: str, t: float) -> float | None:
    q = query.lower()
    phase = (t % 300) / 300  # one OOM cycle every 5 minutes
    if "restarts" in q:
        return 1.0 if phase < 0.2 else 0.0
    if "resource_limits" in q:
        return float(LIMIT)
    if "memory" in q:
        return LIMIT * (0.55 + 0.45 * min(1.0, phase * 1.15))
    if "cpu" in q:
        return 0.35 + 0.3 * math.sin(phase * math.pi)
    if "terminated_reason" in q:
        return 1.0
    return None


def labels_for(query: str) -> dict[str, str]:
    labels = dict(POD)
    if "terminated_reason" in query:
        labels["reason"] = "OOMKilled"
    return labels


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep demo output quiet
        pass

    def _send(self, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlparse(self.path)
        params = {k: v[0] for k, v in parse_qs(url.query).items()}
        query = params.get("query", "")
        if url.path == "/api/v1/query":
            v = value_at(query, time.time())
            result = [] if v is None else [{"metric": labels_for(query), "value": [time.time(), str(v)]}]
            return self._send({"status": "success", "data": {"resultType": "vector", "result": result}})
        if url.path == "/api/v1/query_range":
            start, end = float(params["start"]), float(params["end"])
            step = max(1.0, float(params.get("step", 60)))
            values = []
            t = start
            while t <= end:
                v = value_at(query, t)
                if v is not None:
                    values.append([t, str(v)])
                t += step
            result = [{"metric": labels_for(query), "values": values}] if values else []
            return self._send({"status": "success", "data": {"resultType": "matrix", "result": result}})
        if url.path == "/-/healthy":
            return self._send({"status": "success"})
        self.send_error(404)
        return None


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=9099)
    a = p.parse_args()
    ThreadingHTTPServer((a.host, a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
