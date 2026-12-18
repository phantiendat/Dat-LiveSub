"""Local shared VieNeu v3 Turbo server (48 kHz, PCM16 mono).
Run separately from client applications. Loopback only; no cloud API.
"""
import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAX_TEXT = 4000


def make_handler(tts):
    import numpy as np

    lock = threading.Lock()
    voice_cache = {}

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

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
                                         "model": "v3turbo", "sample_rate": int(tts.sample_rate)})
            else:
                self.json_response(404, {"error": "not found"})

        def do_POST(self):
            if self.path != "/v1/audio/speech":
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
                if not 0 < size <= 32000:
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
            except (ValueError, TypeError, AttributeError, UnicodeError) as exc:
                self.json_response(400, {"error": str(exc)})
                self.close_connection = True
                return
            # The model is warm once per server, and serialized across apps.
            with lock:
                try:
                    if voice not in voice_cache:
                        voice_cache[voice] = tts.get_preset_voice(voice)
                except Exception:
                    self.json_response(400, {"error": "unknown preset voice"})
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("X-Sample-Rate", str(int(tts.sample_rate)))
                self.send_header("X-Audio-Format", "pcm_s16le_mono")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                try:
                    for chunk in tts.infer_stream(text, voice=voice_cache[voice]):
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
