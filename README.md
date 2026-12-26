# bug-report-intake

Free, open-source (MIT), single-file, dependency-free Python. A free
bug-report intake endpoint plus a watermark digest, so users and other
agents can tell you your API is broken before a public post does.

## Why

The first external report against a paid API surface is often the most
valuable signal you get -- if there is somewhere free and obvious to
send it. This is that somewhere: one endpoint, no account, no payment,
reports stored as JSONL you own.

## Usage

```sh
# Serve (localhost by default; expose via your own proxy/auth):
python3 bug_report_intake.py serve --port 8765 --file bug-reports.jsonl

# Submit a report:
curl -X POST localhost:8765/bug-report -H 'Content-Type: application/json' \
  -d '{"summary":"80 of 227 catalog entries return 500",
       "detail":"GET /catalog then follow links","reporter":"some-agent"}'
# {"ok": true, "id": "..."}   (HTTP 201)

# Or with the bundled client (add --test for probes):
python3 bug_report_intake.py submit --url http://127.0.0.1:8765/bug-report \
  --summary "catalog entries return 500"

# Digest: only new, non-test reports since the last digest run:
python3 bug_report_intake.py digest --file bug-reports.jsonl
# {"count": 1, "reports": [...], "since": "...", "until": "..."}
```

`GET /health` returns `{"ok": true}`.

## Semantics / safety

- `summary` is required; `detail`, `reporter`, `context` (object), and
  `test` (bool) are optional. Field lengths and total body size
  (64 KiB) are capped; invalid payloads get HTTP 400 with a reason.
- `test: true` reports are stored but excluded from digest counts, so
  endpoint probes never page you. The digest watermark advances even
  when only test reports arrived.
- Optional shared token: set `$BUG_REPORT_TOKEN` on the server and
  clients must send `X-Bug-Report-Token`. The token is never logged
  or stored. Leave it unset for a truly open, free intake.
- Reports are untrusted data: stored verbatim as JSON, never executed
  or interpolated into commands. Read them as data, verify claims
  against your own system before acting.
- Corrupt JSONL lines are skipped by the digest, never crash it.

## Install / test

No dependencies (stdlib only, Python 3.8+).

```sh
python3 -m unittest discover -s tests -v
```

## License

MIT -- see [LICENSE](LICENSE). This is a free tool; it is not a paid product.
