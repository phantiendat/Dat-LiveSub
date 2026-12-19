"""Loopback-only on-demand proxy for the two DAT model servers."""
import http.client
import json
import os
import signal
import subprocess
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path.home() / "Library/Application Support/DAT-AI"
IDLE = int(os.environ.get("DAT_AI_IDLE_SECONDS", "300"))


class Model:
    def __init__(self, name, port, health, idle=IDLE):
        self.name, self.port, self.health, self.idle = name, port, health, idle
        self.lock = threading.Lock()
        self.process = None
        self.active = 0
        self.leases = {}
        self.last = time.monotonic()

    def start(self):
        # Called with lock held. A single child owns the model even under concurrent requests.
        if self.process is not None and self.process.poll() is None:
            return
        env = os.environ.copy()
        env["DAT_VIENEU_PORT" if self.name == "VieNeu" else "DAT_WHISPERX_PORT"] = str(self.port)
        self.process = subprocess.Popen([str(ROOT / "services" / self.name / "run.sh")], env=env)

    def ready(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=1)
        try:
            conn.request("GET", "/health")
            response = conn.getresponse()
            return response.status == 200 and json.loads(response.read(8192)).get("service") == self.health["service"]
        except (OSError, ValueError, http.client.HTTPException):
            return False
        finally:
            conn.close()

    def enter(self):
        with self.lock:
            self.active += 1
            self.start()
            child = self.process
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline:
            if child.poll() is not None:
                raise RuntimeError("model exited during startup")
            if self.ready():
                return
            time.sleep(0.5)
        raise TimeoutError("model startup timed out")

    def leave(self):
        with self.lock:
            self.active -= 1
            self.last = time.monotonic()

    def lease(self, token, release=False):
        with self.lock:
            if release:
                self.leases.pop(token, None)
                if not self.leases:
                    self.last = time.monotonic() - self.idle
            else:
                self.leases[token] = time.monotonic() + 60
                self.start()

    def reap(self, force=False):
        with self.lock:
            now = time.monotonic()
            self.leases = {k: expiry for k, expiry in self.leases.items() if expiry > now}
            if self.leases and not force:
                return
            if self.process is None or (not force and
                    (self.active or time.monotonic() - self.last < self.idle)):
                return
            child = self.process
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
            self.process = None


def handler(model):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, data, headers=()):
            self.send_response(status)
            for key, value in headers:
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path != "/health":
                self.reply(404, b"")
                return
            installed = os.access(ROOT / "services" / model.name / "run.sh", os.X_OK)
            data = dict(model.health, ready=installed, state="warm" if model.ready() else "cold")
            self.reply(200 if installed else 503, json.dumps(data).encode(), [("Content-Type", "application/json")])

        def session(self, release=False):
            if model.name != "WhisperX" or self.headers.get("Origin"):
                return False
            parts = self.path.split("/")
            if len(parts) != 3 or parts[1] != "session":
                return False
            try:
                token = str(uuid.UUID(parts[2]))
                model.lease(token, release)
            except (ValueError, OSError):
                self.reply(503, b"")
                return True
            self.reply(200, b"")
            return True

        def do_DELETE(self):
            if not self.session(release=True):
                self.reply(404, b"")

        def do_POST(self):
            if self.session():
                return
            paths = ("/v1/audio/speech", "/v1/audio/clone") if model.name == "VieNeu" else ("/v1/transcribe",)
            if self.path.split("?")[0] not in paths or self.headers.get("Origin") or self.headers.get("Transfer-Encoding"):
                self.reply(403, b"")
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 8_000_000:
                    raise ValueError()
            except ValueError:
                self.reply(400, b"")
                return
            self.connection.settimeout(60)
            body = self.rfile.read(size)
            if len(body) != size:
                self.reply(400, b"")
                return
            entered = False
            try:
                entered = True
                model.enter()
                conn = http.client.HTTPConnection("127.0.0.1", model.port, timeout=300)
                try:
                    conn.request("POST", self.path, body, {"Content-Type": self.headers.get("Content-Type", "application/octet-stream")})
                    response = conn.getresponse()
                    data = response.read(20_000_001)
                    if len(data) > 20_000_000:
                        raise ValueError("response too large")
                    headers = [(k, v) for k, v in response.getheaders()
                               if k.lower() in ("content-type", "x-audio-format", "x-sample-rate")]
                    self.reply(response.status, data, headers)
                finally:
                    conn.close()
            except (OSError, RuntimeError, ValueError, http.client.HTTPException) as exc:
                self.log_error("model request failed: %s", exc)
                self.reply(503, b'{"error":"model unavailable"}', [("Content-Type", "application/json")])
            finally:
                if entered:
                    model.leave()

        def log_message(self, *args):
            pass
    return Handler


def main():
    models = [
        Model("VieNeu", 28766, dict(service="dat-vieneu", model="v3turbo", sample_rate=48000,
                                  capabilities=["preset", "clone_wav", "batch_priority"])),
        Model("WhisperX", 28767, dict(service="dat-whisperx", model="large-v3-turbo", sample_rate=16000, version="3.8.6")),
    ]
    servers = [ThreadingHTTPServer(("127.0.0.1", port), handler(model))
               for port, model in zip((18766, 18767), models)]
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    while not stop.wait(2):
        for model in models:
            model.reap()
    for server in servers:
        server.shutdown()
    for model in models:
        model.reap(force=True)


if __name__ == "__main__":
    main()
