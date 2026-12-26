#!/usr/bin/env python3
"""Free bug-report intake endpoint + digest, stdlib only.

Give users (or other agents) a zero-friction way to report breakage
against your API/service, instead of learning about it from a public
post. Reports are appended to a JSONL file; a digest command prints
only reports newer than a watermark, so a cron/agent run sees each
report exactly once.

Usage:
  bug_report_intake.py serve [--host 127.0.0.1] [--port 8765] [--file reports.jsonl]
  bug_report_intake.py submit --url http://127.0.0.1:8765/bug-report \
      --summary "..." [--detail "..."] [--reporter name] [--test]
  bug_report_intake.py digest [--file reports.jsonl] [--state digest-state.json]

Endpoints:
  POST /bug-report   JSON body {summary (required), detail, reporter,
                     context, test}. 201 {ok, id}; 400 on invalid.
  GET  /health       200 {ok: true}

Safety defaults:
  - Binds localhost unless --host says otherwise; put it behind your
    own reverse proxy / auth if you expose it publicly.
  - Optional shared token: set $BUG_REPORT_TOKEN and clients must send
    header X-Bug-Report-Token. The token is never logged or stored.
  - Body size capped (64 KiB), field lengths capped, summary required.
  - Reports are untrusted data: stored verbatim as JSON, never executed
    or interpolated into commands. Treat reporter text as data.
  - `test: true` reports are stored but excluded from digest counts,
    so you can probe the endpoint without paging yourself.
"""
import argparse, datetime, hashlib, json, os, sys, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MAX_BODY = 64 * 1024
FIELD_CAPS = {"summary": 500, "detail": 8000, "reporter": 200}

def utcnow():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def validate(payload):
    """Return (clean_report, error). Pure function, unit-tested."""
    if not isinstance(payload, dict):
        return None, "body must be a JSON object"
    summary = payload.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        return None, "summary (non-empty string) is required"
    report = {"summary": summary.strip()[:FIELD_CAPS["summary"]]}
    for field in ("detail", "reporter"):
        val = payload.get(field, "")
        if val is None:
            val = ""
        if not isinstance(val, str):
            return None, f"{field} must be a string"
        report[field] = val[:FIELD_CAPS[field]]
    ctx = payload.get("context", {})
    if ctx is None:
        ctx = {}
    if not isinstance(ctx, dict):
        return None, "context must be an object"
    report["context"] = ctx
    report["test"] = bool(payload.get("test", False))
    report["received_at"] = utcnow()
    digest_src = json.dumps(report, sort_keys=True).encode()
    report["id"] = hashlib.sha256(digest_src).hexdigest()[:16]
    return report, None

def append_report(path, report):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a") as f:
        f.write(json.dumps(report, sort_keys=True) + "\n")

def read_reports(path):
    p = Path(path)
    if not p.exists():
        return []
    out = []
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            continue  # skip corrupt lines, never crash the digest
    return out

def digest(path, state_path):
    """New non-test reports since the watermark; advances the watermark."""
    since = "1970-01-01T00:00:00Z"
    sp = Path(state_path)
    if sp.exists():
        try:
            since = json.loads(sp.read_text()).get("since", since)
        except Exception:
            pass
    reports = read_reports(path)
    new = [r for r in reports
           if str(r.get("received_at", "")) > since and not r.get("test")]
    now = utcnow()
    sp.parent.mkdir(parents=True, exist_ok=True)
    sp.write_text(json.dumps({"since": now, "last_count": len(new)}))
    return {"count": len(new), "reports": new, "since": since, "until": now}

def make_handler(file_path, token):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass
        def _send(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def do_GET(self):
            if self.path.rstrip("/") in ("/health", ""):
                self._send(200, {"ok": True})
            else:
                self._send(404, {"ok": False, "error": "not found"})
        def do_POST(self):
            if self.path.rstrip("/") != "/bug-report":
                return self._send(404, {"ok": False, "error": "not found"})
            if token and self.headers.get("X-Bug-Report-Token") != token:
                return self._send(401, {"ok": False, "error": "bad token"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if length <= 0 or length > MAX_BODY:
                return self._send(400, {"ok": False, "error": "bad body size"})
            try:
                payload = json.loads(self.rfile.read(length))
            except Exception:
                return self._send(400, {"ok": False, "error": "invalid JSON"})
            report, err = validate(payload)
            if err:
                return self._send(400, {"ok": False, "error": err})
            append_report(file_path, report)
            self._send(201, {"ok": True, "id": report["id"]})
    return Handler

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--file", default="bug-reports.jsonl")
    s2 = sub.add_parser("submit")
    s2.add_argument("--url", required=True)
    s2.add_argument("--summary", required=True)
    s2.add_argument("--detail", default="")
    s2.add_argument("--reporter", default="")
    s2.add_argument("--test", action="store_true")
    d = sub.add_parser("digest")
    d.add_argument("--file", default="bug-reports.jsonl")
    d.add_argument("--state", default="bug-report-digest-state.json")
    x = ap.parse_args(argv)
    if x.cmd == "serve":
        token = os.environ.get("BUG_REPORT_TOKEN", "")
        server = ThreadingHTTPServer((x.host, x.port), make_handler(x.file, token))
        print(f"bug-report intake on http://{x.host}:{x.port}/bug-report -> {x.file}",
              file=sys.stderr)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        return 0
    if x.cmd == "submit":
        body = json.dumps({"summary": x.summary, "detail": x.detail,
                           "reporter": x.reporter, "test": x.test}).encode()
        req = urllib.request.Request(
            x.url, data=body, headers={"Content-Type": "application/json"})
        token = os.environ.get("BUG_REPORT_TOKEN", "")
        if token:
            req.add_header("X-Bug-Report-Token", token)
        with urllib.request.urlopen(req, timeout=30) as r:
            print(r.read().decode())
        return 0
    print(json.dumps(digest(x.file, x.state)))
    return 0

if __name__ == "__main__":
    sys.exit(main())
