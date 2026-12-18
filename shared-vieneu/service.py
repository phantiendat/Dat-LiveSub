"""Local shared VieNeu v3 Turbo server (48 kHz, PCM16 mono).
Run separately from client applications. Loopback only; no cloud API.
"""
import argparse
import base64
from contextlib import contextmanager
import io
import json
from pathlib import Path
import tempfile
import threading
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAX_TEXT = 4000
MAX_REFERENCE_BYTES = 800000  # mono PCM WAV, up to 8 s at 48 kHz


class PriorityGate:
    """Never interrupt synthesis; admit waiting live clients before batch clients."""
    def __init__(self):
        self.condition = threading.Condition()
        self.active = False
        self.live_waiting = 0

    @contextmanager
    def acquire(self, batch=False):
        with self.condition:
            if not batch:
                self.live_waiting += 1
            try:
                self.condition.wait_for(lambda: not self.active and (not batch or not self.live_waiting))
                self.active = True
            finally:
                if not batch:
                    self.live_waiting -= 1
        try:
            yield
        finally:
            with self.condition:
                self.active = False
                self.condition.notify_all()


def decode_reference(value):
    if not isinstance(value, str):
        raise ValueError("reference_wav_base64 must be a string")
    raw = base64.b64decode(value, validate=True)
    if not 44 <= len(raw) <= MAX_REFERENCE_BYTES:
        raise ValueError("reference WAV size outside limits")
    try:
        with wave.open(io.BytesIO(raw), "rb") as f:
            rate = f.getframerate()
            frames = f.getnframes()
            if f.getnchannels() != 1 or f.getsampwidth() != 2 or not 8000 <= rate <= 48000:
                raise ValueError("reference must be mono PCM16 WAV (8–48 kHz)")
            if not 0.1 <= frames / rate <= 8 or len(f.readframes(frames)) != frames * 2:
                raise ValueError("invalid reference duration or truncated WAV")
    except (wave.Error, EOFError) as exc:
        raise ValueError("invalid reference WAV") from exc
    return raw


def make_handler(tts):
    import numpy as np

    gate = PriorityGate()
    voice_cache = {}

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def setup(self):
            super().setup()
            self.connection.settimeout(60)

        def json_response(self, status, payload):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/health":
                self.json_response(200, {"service": "dat-vieneu", "ready": True,
                                         "model": "v3turbo", "sample_rate": int(tts.sample_rate),
                                         "capabilities": ["preset", "clone_wav", "batch_priority"]})
            else:
                self.json_response(404, {"error": "not found"})

        def do_POST(self):
            clone = self.path == "/v1/audio/clone"
            if self.path != "/v1/audio/speech" and not clone:
                self.json_response(404, {"error": "not found"})
                self.close_connection = True
                return
            # No CORS and only JSON. Reject cross-origin browser requests.
            if self.headers.get("Origin") or self.headers.get_content_type() != "application/json":
                self.json_response(403, {"error": "local JSON client required"})
                self.close_connection = True
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if self.headers.get("Transfer-Encoding") or not 0 < size <= (1100000 if clone else 32000):
                    raise ValueError("invalid request size")
                req = json.loads(self.rfile.read(size))
                text = req.get("input")
                voice = req.get("voice") or None
                if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
                    raise ValueError("invalid input")
                if voice is not None and not isinstance(voice, str):
                    raise ValueError("invalid voice")
                if req.get("model", "v3turbo") != "v3turbo":
                    raise ValueError("model must be v3turbo")
                if req.get("response_format", "pcm") != "pcm":
                    raise ValueError("only raw PCM is supported")
                if float(req.get("speed", 1)) != 1:
                    raise ValueError("speed must be 1; adjust playback client-side")
                priority = req.get("priority", "live" if not clone else "batch")
                if priority not in ("live", "batch"):
                    raise ValueError("invalid priority")
                reference = decode_reference(req.get("reference_wav_base64")) if clone else None
            except (ValueError, TypeError, AttributeError, UnicodeError) as exc:
                self.json_response(400, {"error": str(exc)})
                self.close_connection = True
                return
            # The model is warm once per server, and serialized across apps.
            with gate.acquire(batch=priority == "batch"), tempfile.TemporaryDirectory(prefix="dat-vieneu-") as tmp:
                try:
                    if clone:
                        ref_path = Path(tmp) / "reference.wav"
                        ref_path.write_bytes(reference)
                        stream = tts.infer_stream(text, ref_audio=str(ref_path))
                    else:
                        if voice not in voice_cache:
                            voice_cache[voice] = tts.get_preset_voice(voice)
                        stream = tts.infer_stream(text, voice=voice_cache[voice])
                except Exception:
                    self.json_response(400, {"error": "invalid voice or reference"})
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("X-Sample-Rate", str(int(tts.sample_rate)))
                self.send_header("X-Audio-Format", "pcm_s16le_mono")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                try:
                    for chunk in stream:
                        audio = np.asarray(chunk, dtype=np.float32).reshape(-1)
                        pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
                        if pcm:
                            self.wfile.write(f"{len(pcm):x}\r\n".encode("ascii") + pcm + b"\r\n")
                            self.wfile.flush()
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                except Exception as exc:
                    # No terminating chunk: client detects incomplete speech and recovers.
                    self.log_error("speech stream failed: %s", type(exc).__name__)
                    self.close_connection = True
                finally:
                    close = getattr(stream, "close", None)
                    if close:
                        close()

        def log_message(self, fmt, *args):
            # No utterance content in routine logs.
            super().log_message(fmt, *args)

    return Handler


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=18766)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("port must be between 1024 and 65535")
    # Bind first so a second instance cannot load another resident model.
    server = ThreadingHTTPServer(("127.0.0.1", args.port), BaseHTTPRequestHandler)
    try:
        from vieneu import Vieneu
        tts = Vieneu(mode="v3turbo", precision="fp32")
        tts.infer("Xin chào.", voice=tts.get_preset_voice(None), show_progress=False)
        server.RequestHandlerClass = make_handler(tts)
        print(f"VieNeu v3 Turbo ready at http://127.0.0.1:{args.port}", flush=True)
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
