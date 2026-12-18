"""Thin client. No VieNeu imports, model download, or weights.
Preserves the original Swift player's framed streaming protocol over stdin/stdout.
"""
import http.client
import json
import os
import struct
import sys

OUT = sys.stdout.buffer
PORT = int(os.environ.get("DAT_VIENEU_PORT", "18766"))


def u32(n):
    OUT.write(struct.pack("<I", n))


def speech(req):
    # A fresh TCP connection per utterance; the shared model stays warm.
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=25)
    header_sent = False
    try:
        body = json.dumps({"model": "v3turbo", "input": req["text"],
                           "voice": req.get("voice"), "response_format": "pcm",
                           "speed": 1}, ensure_ascii=False).encode("utf-8")
        conn.request("POST", "/v1/audio/speech", body=body,
                     headers={"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200 or response.getheader("X-Audio-Format") != "pcm_s16le_mono":
            raise RuntimeError(f"shared service HTTP {response.status}")
        sr = int(response.getheader("X-Sample-Rate", "0"))
        if not 4000 <= sr <= 192000:
            raise RuntimeError("invalid sample rate")
        u32(sr)
        OUT.flush()
        header_sent = True
        pending = b""
        while True:
            # read1 returns available bytes without waiting for a whole sentence.
            chunk = response.read1(16384)
            if not chunk:
                break
            chunk = pending + chunk
            end = len(chunk) - len(chunk) % 2
            pending = chunk[end:]
            if end:
                u32(end)
                OUT.write(chunk[:end])
                OUT.flush()
        if pending:
            raise RuntimeError("partial PCM sample")
    except Exception as exc:
        print(f"VieNeu bridge: {exc}", file=sys.stderr, flush=True)
        if not header_sent:
            # Invalid sample rate makes Swift reset the bridge and complete the queue.
            u32(0)
            OUT.flush()
            return False
        # A stream interrupted after a header must not look like a successful sentence.
        return False
    finally:
        conn.close()
    u32(0)
    OUT.flush()
    return True


def main():
    u32(1)
    OUT.flush()
    for line in sys.stdin:
        try:
            req = json.loads(line)
        except ValueError:
            u32(0)
            OUT.flush()
            return
        if not speech(req):
            return


if __name__ == "__main__":
    main()
