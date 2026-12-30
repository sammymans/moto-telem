from http.server import ThreadingHTTPServer
import json
import threading
import time
import unittest
from urllib.request import urlopen

from volkswagen.server import Handler, STATE, STOP, poll_loop


class ServerTests(unittest.TestCase):
    def test_simulate_ui_api(self):
        STOP.clear()
        args = type("Args", (), {
            "simulate": True, "replay": None, "bitrate": 500000, "sample_point": 85,
            "padding": "00", "request_id": "7DF", "extended": False, "seconds": None,
            "interval": 0.1,
        })()
        worker = threading.Thread(target=poll_loop, args=(args,), daemon=True)
        worker.start()
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            deadline = time.time() + 5
            payload = {}
            while time.time() < deadline:
                with urlopen(f"http://127.0.0.1:{port}/api/live", timeout=1) as response:
                    payload = json.loads(response.read().decode())
                if payload.get("pids", {}).get("rpm"):
                    break
                time.sleep(0.1)
            self.assertEqual(payload.get("source"), "simulate")
            self.assertIn("rpm", payload.get("pids", {}))
            with urlopen(f"http://127.0.0.1:{port}/", timeout=1) as response:
                html = response.read().decode()
            self.assertIn("Live gauges", html)
            with urlopen(f"http://127.0.0.1:{port}/app.js", timeout=1) as response:
                self.assertIn("EventSource", response.read().decode())
        finally:
            STOP.set()
            server.shutdown()
            server.server_close()
            worker.join(timeout=2)
            STATE.update(status="stopped", pids={})
