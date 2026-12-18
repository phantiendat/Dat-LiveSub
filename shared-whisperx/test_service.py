"""HTTP tests using fake inference; no actual model downloads."""
import http.client
import json
import threading
import time
import unittest
from http.server import ThreadingHTTPServer

import numpy as np
from service import make_handler


class FakeASR:
    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()
        self.block = False
        self.calls = []

    def transcribe(self, audio, **kwargs):
        self.calls.append((audio.copy(), kwargs))
        if self.block:
            self.started.set()
            self.release.wait(3)
        return {"segments": [{"start": 0, "end": 0.1, "text": " Xin chào "}],
                "language": kwargs["language"]}


class TestService(unittest.TestCase):
    def setUp(self):
        self.model = FakeASR()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.model))
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.model.release.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(3)

    def call(self, path="/v1/transcribe?language=vi", body=None, headers=None):
        if body is None:
            body = np.full(1600, 8192, dtype="<i2").tobytes()
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            c.request("POST", path, body, headers or {"Content-Type": "application/octet-stream"})
            r = c.getresponse()
            return r.status, json.loads(r.read())
        finally:
            c.close()

    def test_health(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            c.request("GET", "/health")
            r = c.getresponse()
            self.assertEqual(r.status, 200)
            body = json.loads(r.read())
            self.assertEqual(body["service"], "dat-whisperx")
            self.assertEqual(body["version"], "3.8.6")
            self.assertTrue(body["ready"])
        finally:
            c.close()

    def test_pcm_and_language(self):
        code, result = self.call()
        self.assertEqual(code, 200)
        self.assertEqual(result["text"], "Xin chào")
        self.assertEqual(result["language"], "vi")
        self.assertEqual(result["segments"][0]["end"], 0.1)
        audio, kwargs = self.model.calls[0]
        self.assertEqual(audio.dtype, np.float32)
        self.assertEqual(len(audio), 1600)
        self.assertTrue(np.all(audio == 0.25))
        self.assertEqual(kwargs, {"batch_size": 1, "language": "vi", "task": "transcribe"})

    def test_invalid_pcm_and_language(self):
        self.assertEqual(self.call(body=b"0")[0], 400)
        self.assertEqual(self.call(path="/v1/transcribe?language=zh-Hans")[0], 400)
        self.assertEqual(len(self.model.calls), 0)

    def test_cross_origin_rejected(self):
        self.assertEqual(self.call(headers={"Content-Type": "application/octet-stream",
                                            "Origin": "https://example.org"})[0], 403)
        self.assertEqual(len(self.model.calls), 0)

    def test_busy_and_reuse(self):
        self.model.block = True
        first = []
        worker = threading.Thread(target=lambda: first.append(self.call()))
        worker.start()
        try:
            self.assertTrue(self.model.started.wait(1))
            self.assertEqual(self.call(path="/v1/transcribe?language=en")[0], 503)
            self.assertEqual(len(self.model.calls), 1)
        finally:
            self.model.release.set()
            worker.join(5)
        self.assertEqual(first[0][0], 200)
        self.assertEqual(self.call(path="/v1/transcribe?language=ja")[0], 200)
        self.assertEqual(len(self.model.calls), 2)


if __name__ == "__main__":
    unittest.main()
