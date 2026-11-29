"""Serve a synthetic HUD, transcribe short command clips and read back draft text locally."""
import json
import os
import shutil
import subprocess
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from collections import deque
from threading import BoundedSemaphore, Lock
import time as _t
from commands import decoder, recognize
VOICE_ENGINE = os.getenv("VOICE_ENGINE", "vosk").strip().lower()
try:
    from commands import recognize_vosk, vosk_model
    if VOICE_ENGINE == "vosk":
        vosk_model()
    VOSK_OK = True
except Exception as _e:
    VOSK_OK = False
    print(f"Vosk unavailable, using PocketSphinx fallback: {_e}", flush=True)

ROOT = Path(__file__).resolve().parents[1]
SPEECH_SLOTS = BoundedSemaphore(2)
TTS = shutil.which("espeak-ng")
SPEAKERS = BoundedSemaphore(2)
_RATE_LOCK = Lock()
_RATE_HITS = {}
_RATE_MAX = 30
_RATE_WINDOW = 10.0
def _rate_ok(ip):
    now = _t.monotonic()
    with _RATE_LOCK:
        dq = _RATE_HITS.setdefault(ip, deque())
        while dq and now - dq[0] > _RATE_WINDOW:
            dq.popleft()
        if len(dq) >= _RATE_MAX:
            return False
        dq.append(now)
        return True

class Handler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/api/health":
            self.respond(200, {"service": "CHAKRA Voice HUD", "offlineVoice": True,
                               "localReadback": bool(TTS), "fixture": "synthetic"})
        else:
            super().do_GET()

    def list_directory(self, path):
        self.send_error(404)

    def send_bytes(self, status, body, mime):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def respond(self, status, result):
        self.send_bytes(status, json.dumps(result).encode(), "application/json")

    def do_POST(self):
        if not _rate_ok(self.client_address[0]):
            self.respond(429, {"error": "Too many requests. Please slow down."})
            return
        speech = self.path == "/api/recognize"
        if not speech and self.path != "/api/readback":
            self.respond(404, {"error": "Unknown route"})
            return
        expected = "application/octet-stream" if speech else "text/plain"
        if self.headers.get_content_type() != expected:
            self.respond(415, {"error": "Unsupported media type"})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = 0
        if not (3200 <= size <= 384000 and size % 2 == 0 if speech else 1 <= size <= 4096):
            self.respond(400, {"error": "Invalid request size"})
            return
        self.connection.settimeout(10)
        try:
            data = self.rfile.read(size)
        except TimeoutError:
            self.respond(408, {"error": "Request timed out"})
            return
        if len(data) != size:
            self.respond(400, {"error": "Incomplete request"})
            return
        if speech:
            if not SPEECH_SLOTS.acquire(blocking=False):
                self.respond(503, {"error": "Voice service busy. Please repeat."})
                return
            try:
                self.respond(200, recognize_vosk(data) if (VOSK_OK and VOICE_ENGINE == "vosk") else recognize(decoder(), data))
            finally:
                SPEECH_SLOTS.release()
        elif not TTS or not SPEAKERS.acquire(blocking=False):
            self.respond(503, {"error": "Read-back unavailable"})
        else:
            try:
                text = data.decode("utf-8").strip()
                wav = subprocess.run([TTS, "--stdout", "--stdin", "-v", "en", "-s", "160"],
                                     input=text.encode("utf-8"), capture_output=True, check=True, timeout=8)
                self.send_bytes(200, wav.stdout, "audio/wav")
            except (ValueError, subprocess.SubprocessError):
                self.respond(400, {"error": "Could not read back this text"})
            finally:
                SPEAKERS.release()

if __name__ == "__main__":
    directory = ROOT / "dist"
    if not (directory / "index.html").is_file():
        raise SystemExit("Run npm run build first.")
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "4174"))
    print(f"CHAKRA ready at http://{host}:{port}", flush=True)
    ThreadingHTTPServer((host, port), partial(Handler, directory=str(directory))).serve_forever()
