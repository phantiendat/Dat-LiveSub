"""WhisperX shared ASR for trusted local applications. One resident model, loopback only."""
import argparse
import json
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

RATE = 16000
MODEL = "large-v3-turbo"
VERSION = "3.8.6"
MAX_BYTES = RATE * 2 * 30
MIN_BYTES = RATE * 2 // 10


def make_handler(model, model_id=MODEL):
    import numpy as np

    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def setup(self):
            super().setup()
            self.connection.settimeout(20)

        def send_json(self, status, value):
            body = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path != "/health":
                self.send_json(404, {"error": "not found"})
                return
            self.send_json(200, {"service": "dat-whisperx", "ready": True,
                                 "version": VERSION, "model": model_id, "sample_rate": RATE})

        def reject(self, status, message):
            self.close_connection = True
            self.send_json(status, {"error": message})

        def do_POST(self):
            path = urlsplit(self.path)
            if path.path != "/v1/transcribe":
                self.reject(404, "not found")
                return
            # No web origin / CORS. Raw signed 16-bit little-endian mono at 16 kHz.
            if self.headers.get("Origin") or self.headers.get_content_type() != "application/octet-stream":
                self.reject(403, "local PCM client required")
                return
            if self.headers.get("Transfer-Encoding"):
                self.reject(400, "Content-Length required")
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                query = parse_qs(path.query)
                language = query.get("language", ["en"])[0]
                # Require explicit language; avoid per-chunk detection latency.
                if len(language) != 2 or not language.isascii() or not language.isalpha():
                    raise ValueError("language must be a two-letter code")
                if not MIN_BYTES <= size <= MAX_BYTES or size % 2:
                    raise ValueError("PCM length must be 0.1–30 seconds in whole samples")
                raw = self.rfile.read(size)
                if len(raw) != size:
                    raise ValueError("incomplete audio")
            except (ValueError, TimeoutError, socket.timeout) as exc:
                self.reject(400, str(exc))
                return
            # Live traffic never waits behind an unbounded service-side queue.
            # Caller can drop stale audio or retry when a batch client releases the model.
            if not lock.acquire(timeout=0.25):
                self.send_json(503, {"error": "model busy"})
                return
            try:
                audio = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
                started = time.monotonic()
                result = model.transcribe(audio, batch_size=1, language=language, task="transcribe")
                segments = [{"start": float(s["start"]), "end": float(s["end"]),
                             "text": str(s["text"]).strip()} for s in result.get("segments", [])
                            if str(s["text"]).strip()]
                payload = {"text": " ".join(s["text"] for s in segments), "segments": segments,
                           "language": result.get("language", language),
                           "processing_ms": round((time.monotonic() - started) * 1000)}
            except Exception as exc:
                self.log_error("ASR failed: %s", type(exc).__name__)
                self.send_json(500, {"error": "transcription failed"})
                return
            finally:
                lock.release()
            self.send_json(200, payload)

        def log_message(self, fmt, *args):
            # Do not include speech text or audio in logs.
            super().log_message(fmt, *args)

    return Handler


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=18767)
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535 or not 1 <= args.threads <= 10:
        parser.error("invalid port or thread count")
    # Bind before loading weights to prevent duplicate server at the same port.
    server = ThreadingHTTPServer(("127.0.0.1", args.port), BaseHTTPRequestHandler)
    try:
        from importlib.metadata import version
        import torch
        import whisperx
        if version("whisperx") != VERSION:
            raise RuntimeError(f"Expected WhisperX {VERSION}; inspect runtime first")
        torch.set_num_threads(args.threads)
        offline = os.environ.get("HF_HUB_OFFLINE", "1") == "1"
        model = whisperx.load_model(
            MODEL, "cpu", compute_type="int8", threads=args.threads,
            local_files_only=offline, vad_method="pyannote",
            asr_options={"beam_size": 1, "best_of": 1},
        )
        server.RequestHandlerClass = make_handler(model)
        print(f"WhisperX {VERSION} / {MODEL} ready at http://127.0.0.1:{args.port}", flush=True)
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
