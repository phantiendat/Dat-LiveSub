"""Contract tests without installing VieNeu weights. Run: python -m unittest discover -s shared-vieneu."""
import http.client
import base64
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import threading
import time
import unittest
import wave
from http.server import ThreadingHTTPServer

import numpy as np
from service import make_handler


class FakeTTS:
    sample_rate = 48000

    def __init__(self):
        self.active = 0
        self.max_active = 0
        self.lock = threading.Lock()

    def get_preset_voice(self, name):
        if name == "invalid":
            raise ValueError(name)
        return name

    def infer_stream(self, text, voice=None, ref_audio=None):
        if ref_audio:
            with wave.open(ref_audio, 'rb') as ref:
                assert ref.getnchannels() == 1
        with self.lock:
            self.active += 1
            self.max_active = max(self.active, self.max_active)
        try:
            yield np.array([0.25, -0.25])
            time.sleep(0.08)
            if text == "fail":
                raise RuntimeError("fake failure")
            yield np.array([0.5, -0.5])
        finally:
            with self.lock:
                self.active -= 1


class ServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tts = FakeTTS()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(cls.tts))
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def request(self, payload, origin=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        headers = {"Content-Type": "application/json"}
        if origin:
            headers["Origin"] = origin
        c.request("POST", "/v1/audio/speech", json.dumps(payload), headers)
        return c, c.getresponse()

    def test_health(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            c.request("GET", "/health")
            resp = c.getresponse()
            self.assertEqual(resp.status, 200)
            self.assertTrue(json.loads(resp.read())["ready"])
        finally:
            c.close()

    def test_two_clients_share_one_model(self):
        errors = []
        def go():
            try:
                c, resp = self.request({"input": "Xin chào", "voice": "Thiện Minh"})
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.getheader("X-Sample-Rate"), "48000")
                self.assertEqual(len(resp.read()), 8)
                c.close()
            except Exception as exc:
                errors.append(exc)
        threads = [threading.Thread(target=go) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(self.tts.max_active, 1)

    def test_invalid(self):
        for payload, origin, status in [
            ({"input": ""}, None, 400),
            ({"input": "Hello", "voice": "invalid"}, None, 400),
            ({"input": "Hello"}, "https://example.com", 403),
        ]:
            c, resp = self.request(payload, origin)
            self.assertEqual(resp.status, status)
            resp.read()
            c.close()

    def test_bridge_stream(self):
        bridge = Path(__file__).resolve().parents[1] / "mac/data/tts/vieneu_bridge.py"
        env = dict(os.environ, DAT_VIENEU_PORT=str(self.port))
        proc = subprocess.Popen([sys.executable, str(bridge)], env=env,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            def read_u32():
                return struct.unpack("<I", proc.stdout.read(4))[0]
            self.assertEqual(read_u32(), 1)
            proc.stdin.write(json.dumps({"text": "Xin chào", "voice": "Thiện Minh"}).encode() + b"\n")
            proc.stdin.flush()
            self.assertEqual(read_u32(), 48000)
            chunks = []
            while (n := read_u32()):
                chunks.append(proc.stdout.read(n))
            self.assertEqual(b"".join(chunks), struct.pack("<hhhh", 8191, -8191, 16383, -16383))
            self.assertGreaterEqual(len(chunks), 2)
            # Same bridge & shared model can process next utterance.
            proc.stdin.write(b'{"text":"Hello"}\n')
            proc.stdin.flush()
            self.assertEqual(read_u32(), 48000)
            while (n := read_u32()):
                proc.stdout.read(n)
        finally:
            proc.stdin.close()
            proc.wait(timeout=3)
            proc.stdout.close()

    def test_interrupted_stream(self):
        c, resp = self.request({"input": "fail"})
        try:
            self.assertEqual(resp.status, 200)
            with self.assertRaises(http.client.IncompleteRead):
                resp.read()
        finally:
            c.close()

    def test_clone_and_reject_bad_reference(self):
        buf = io.BytesIO()
        with wave.open(buf, 'wb') as wav:
            wav.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
            wav.writeframes(b'\x00\x00' * 16000)
        for ref, status in ((base64.b64encode(buf.getvalue()).decode(), 200), ('bad!', 400)):
            c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=3)
            try:
                c.request('POST', '/v1/audio/clone', json.dumps({'input': 'test', 'reference_wav_base64': ref}),
                          {'Content-Type': 'application/json'})
                res = c.getresponse()
                self.assertEqual(res.status, status)
                if status == 200:
                    self.assertEqual(len(res.read()), 8)
                else:
                    res.read()
            finally:
                c.close()


if __name__ == "__main__":
    unittest.main()
