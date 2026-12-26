import json, sys, tempfile, threading, unittest, urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bug_report_intake as bri

class TestValidate(unittest.TestCase):
    def test_ok_and_caps(self):
        r, err = bri.validate({"summary": " broken ", "detail": "x" * 99999})
        self.assertIsNone(err)
        self.assertEqual(r["summary"], "broken")
        self.assertEqual(len(r["detail"]), 8000)
        self.assertTrue(r["id"])
    def test_rejects(self):
        for bad in [{}, {"summary": ""}, {"summary": 3}, "nope",
                    {"summary": "s", "context": [1]}]:
            r, err = bri.validate(bad)
            self.assertIsNone(r); self.assertTrue(err)

class TestDigestAndServer(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            f = str(Path(d) / "reports.jsonl")
            state = str(Path(d) / "state.json")
            server = ThreadingHTTPServer(("127.0.0.1", 0), bri.make_handler(f, ""))
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                port = server.server_address[1]
                for payload in [{"summary": "real bug"},
                                {"summary": "probe", "test": True}]:
                    req = urllib.request.Request(
                        f"http://127.0.0.1:{port}/bug-report",
                        data=json.dumps(payload).encode(),
                        headers={"Content-Type": "application/json"})
                    with urllib.request.urlopen(req, timeout=5) as resp:
                        self.assertEqual(resp.status, 201)
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/health", timeout=5) as resp:
                    self.assertEqual(json.load(resp), {"ok": True})
            finally:
                server.shutdown()
            out = bri.digest(f, state)
            self.assertEqual(out["count"], 1)          # test report excluded
            self.assertEqual(out["reports"][0]["summary"], "real bug")
            self.assertEqual(bri.digest(f, state)["count"], 0)  # watermark
if __name__ == "__main__":
    unittest.main()
