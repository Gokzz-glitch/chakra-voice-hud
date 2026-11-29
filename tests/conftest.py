"""Shared pytest fixtures, multi-environment runners, audio helpers, and QA JSON reporting."""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import random
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.parse
import uuid
import wave

import pytest
import requests

REPO_ROOT = Path(__file__).resolve().parents[1]
SERVER_DIR = REPO_ROOT / "server"
DIST_DIR = REPO_ROOT / "dist"
TESTS_DIR = REPO_ROOT / "tests"
EVIDENCE_DIR = REPO_ROOT / "evidence"

FIXTURE_KEYS = (
    "room",
    "unaddressed",
    "start",
    "frame",
    "correct",
    "confirm",
    "history",
    "end",
    "close",
)

EXPECTED_FIXTURE_TEXT = {
    "room": "",
    "unaddressed": "",
    "start": "chakra start procedure",
    "frame": "chakra mark this frame ascending colon six millimeters",
    "correct": "chakra correct size to sixteen",
    "confirm": "chakra confirm finding",
    "history": "chakra check prior pathology",
    "end": "chakra end procedure",
    "close": "chakra confirm close",
}


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def is_port_open(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def ensure_port_free(port: int, host: str = "127.0.0.1", timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not is_port_open(port, host):
            return
        time.sleep(0.2)
    raise AssertionError(f"Expected port {host}:{port} to be free, but a listener is still active.")


def wait_health(base_url: str, timeout: float = 25.0, proc: subprocess.Popen | None = None) -> dict:
    deadline = time.monotonic() + timeout
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            raise RuntimeError(f"Server exited early with code {proc.returncode}")
        try:
            resp = requests.get(f"{base_url}/api/health", timeout=2.0)
            if resp.status_code == 200:
                return resp.json()
        except Exception as exc:
            last_err = exc
        time.sleep(0.2)
    raise TimeoutError(f"Timed out waiting for {base_url}/api/health (last_err={last_err})")


@contextmanager
def local_server(
    engine: str = "vosk",
    port: int | None = None,
    extra_env: dict[str, str] | None = None,
):
    """Start server/app.py on a local port and tear down cleanly."""
    actual_port = port or free_port()
    base_url = f"http://127.0.0.1:{actual_port}"
    env = os.environ.copy()
    env["HOST"] = "127.0.0.1"
    env["PORT"] = str(actual_port)
    env["VOICE_ENGINE"] = engine
    env["PYTHONUNBUFFERED"] = "1"
    if extra_env:
        env.update(extra_env)

    log_file = tempfile.TemporaryFile(mode="w+b")
    proc = subprocess.Popen(
        [sys.executable, str(SERVER_DIR / "app.py")],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )

    def read_logs() -> str:
        log_file.flush()
        log_file.seek(0)
        return log_file.read().decode("utf-8", errors="replace")

    try:
        try:
            wait_health(base_url, timeout=25.0, proc=proc)
        except Exception as exc:
            logs = read_logs()
            raise RuntimeError(f"local_server({engine}, port={actual_port}) failed: {exc}\n{logs}") from exc
        yield {
            "base_url": base_url,
            "port": actual_port,
            "engine": engine,
            "proc": proc,
            "read_logs": read_logs,
        }
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        log_file.close()


class DockerComposeEnv:
    """Isolated Docker Compose lifecycle wrapper for Env A and deployment tests."""

    def __init__(
        self,
        project_name: str,
        port: int,
        voice_engine: str | None = "vosk",
        extra_env: dict[str, str] | None = None,
        managed_externally: bool = False,
        base_url: str | None = None,
    ):
        self.project_name = project_name
        self.port = port
        self.voice_engine = voice_engine
        self.extra_env = dict(extra_env or {})
        self.managed_externally = managed_externally
        self._base_url = base_url or f"http://127.0.0.1:{port}"

    @property
    def base_url(self) -> str:
        return self._base_url

    def _compose_env(self, env_overrides: dict[str, str | None] | None = None) -> dict[str, str]:
        env = os.environ.copy()
        env.pop("HUD_PORT", None)
        env.pop("VOICE_ENGINE", None)
        env["BUILDKIT_PROGRESS"] = "plain"
        if self.port is not None:
            env["HUD_PORT"] = str(self.port)
        if self.voice_engine is not None:
            env["VOICE_ENGINE"] = self.voice_engine
        env.update(self.extra_env)
        if env_overrides:
            for k, v in env_overrides.items():
                if v is None:
                    env.pop(k, None)
                else:
                    env[k] = str(v)
        return env

    def run(
        self,
        args: list[str],
        env_overrides: dict[str, str | None] | None = None,
        timeout: int = 300,
        check: bool = True,
    ) -> subprocess.CompletedProcess[str]:
        cmd = ["docker", "compose", "-p", self.project_name, *args]
        res = subprocess.run(
            cmd,
            cwd=str(REPO_ROOT),
            env=self._compose_env(env_overrides),
            shell=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        if check and res.returncode != 0:
            raise RuntimeError(
                f"Command {cmd} failed (rc={res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
            )
        return res

    def up(
        self,
        build: bool = False,
        env_overrides: dict[str, str | None] | None = None,
        timeout: int = 300,
    ) -> subprocess.CompletedProcess[str]:
        args = ["up", "-d"]
        if build:
            args.append("--build")
        res = self.run(args, env_overrides=env_overrides, timeout=timeout, check=True)
        effective_port = int((env_overrides or {}).get("HUD_PORT") or self.port)
        target_url = f"http://127.0.0.1:{effective_port}"
        try:
            wait_health(target_url, timeout=45.0)
        except Exception as exc:
            logs = self.logs()
            raise AssertionError(f"Container failed healthcheck on {target_url}: {exc}\n{logs}") from exc
        return res

    def exec(self, *cmd: str, timeout: int = 60, check: bool = True) -> subprocess.CompletedProcess[str]:
        return self.run(["exec", "-T", "hud", *cmd], timeout=timeout, check=check)

    def logs(self) -> str:
        res = self.run(["logs", "hud"], timeout=30, check=False)
        return (res.stdout or "") + (res.stderr or "")

    def down(self, timeout: int = 30) -> None:
        if self.managed_externally:
            return
        self.run(["down", "--remove-orphans", "-t", "5"], timeout=timeout, check=False)


# --- Audio synthesis & manipulation helpers (16 kHz mono int16 LE) ---

def make_silence(ms: int) -> bytes:
    """Return 16 kHz mono 16-bit PCM silence (32 bytes/ms)."""
    return b"\x00" * (ms * 32)


def make_noise(ms: int, amplitude: int = 3000, seed: int = 42) -> bytes:
    """Return deterministic 16 kHz mono 16-bit PCM uniform white noise."""
    n_samples = ms * 16
    rng = random.Random(seed)
    samples = [rng.randint(-amplitude, amplitude) for _ in range(n_samples)]
    return struct.pack(f"<{n_samples}h", *samples)


def prepend_silence(pcm: bytes, ms: int) -> bytes:
    return make_silence(ms) + pcm


def mix_noise(pcm: bytes, scale: float = 0.4, amplitude: int = 1200, seed: int = 42) -> bytes:
    n_samples = len(pcm) // 2
    raw_samples = struct.unpack(f"<{n_samples}h", pcm[: n_samples * 2])
    rng = random.Random(seed)
    mixed = [
        max(-32768, min(32767, int(s * scale) + rng.randint(-amplitude, amplitude)))
        for s in raw_samples
    ]
    return struct.pack(f"<{n_samples}h", *mixed)


def build_fake_mic_wav(out_wav: Path, timeline: list[tuple[int, bytes]], total_sec: int = 82) -> Path:
    """Compose a 16 kHz mono 16-bit WAV placing PCM clips at offset_ms positions."""
    buf = bytearray(total_sec * 32000)
    for offset_ms, pcm in timeline:
        byte_offset = offset_ms * 32
        if byte_offset + len(pcm) > len(buf):
            buf.extend(b"\x00" * (byte_offset + len(pcm) - len(buf)))
        buf[byte_offset : byte_offset + len(pcm)] = pcm
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        wf.writeframes(bytes(buf))
    return out_wav


def synthesize_sapi_pcm(phrase: str, out_dir: Path, stem: str = "custom") -> bytes:
    """Synthesize an arbitrary phrase using Windows SAPI (or espeak-ng on POSIX) + ffmpeg into 16 kHz mono int16 PCM."""
    import shutil

    out_dir.mkdir(parents=True, exist_ok=True)
    wav_path = out_dir / f"{stem}.wav"
    pcm_path = out_dir / f"{stem}.pcm"
    if os.name == "nt":
        safe_phrase = phrase.replace("'", "''")
        ps_script = (
            "$ErrorActionPreference = 'Stop'; "
            "Add-Type -AssemblyName System.Speech; "
            "$v = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            f"try {{ $v.SetOutputToWaveFile('{str(wav_path)}'); $v.Speak('{safe_phrase}') }} "
            "finally { $v.Dispose() }; "
            f"& ffmpeg -y -loglevel error -i '{str(wav_path)}' -ar 16000 -ac 1 -f s16le '{str(pcm_path)}'; "
            "if ($LASTEXITCODE) { throw 'ffmpeg failed' }"
        )
        res = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if res.returncode != 0:
            raise RuntimeError(f"SAPI synthesis failed for {phrase!r}: {res.stderr}")
    else:
        tts = shutil.which("espeak-ng") or shutil.which("espeak")
        if not tts:
            raise RuntimeError("No local speech synthesizer found (requires Windows SAPI or espeak-ng).")
        subprocess.run([tts, "-v", "en", "-s", "150", "-w", str(wav_path), phrase], check=True, timeout=20)
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav_path), "-ar", "16000", "-ac", "1", "-f", "s16le", str(pcm_path)],
            check=True,
            timeout=20,
        )
    return pcm_path.read_bytes()


# --- Session / Function Fixtures ---

@pytest.fixture(scope="session")
def ensure_dist_built() -> Path:
    if not (DIST_DIR / "index.html").is_file():
        npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
        res = subprocess.run(
            [npm_cmd, "run", "build"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=120,
        )
        if res.returncode != 0:
            raise RuntimeError(f"npm run build failed:\n{res.stdout}\n{res.stderr}")
    assert (DIST_DIR / "index.html").is_file()
    return DIST_DIR


@pytest.fixture(scope="session")
def server_env_b(ensure_dist_built):
    with local_server(engine="vosk") as srv:
        yield srv


@pytest.fixture(scope="session")
def server_env_c(ensure_dist_built):
    with local_server(engine="pocketsphinx") as srv:
        yield srv


@pytest.fixture
def isolated_server_factory(ensure_dist_built):
    def _factory(engine: str = "vosk", port: int | None = None, extra_env: dict[str, str] | None = None):
        return local_server(engine=engine, port=port, extra_env=extra_env)

    return _factory


@pytest.fixture(scope="session")
def docker_env_a():
    external_url = os.getenv("CHAKRA_ENV_A_URL")
    if external_url:
        parsed = urllib.parse.urlparse(external_url)
        port = parsed.port or 4183
        project = os.getenv("CHAKRA_ENV_A_PROJECT", "chakra-qa-enva")
        env = DockerComposeEnv(
            project_name=project,
            port=port,
            managed_externally=True,
            base_url=external_url.rstrip("/"),
        )
        wait_health(env.base_url, timeout=30.0)
        yield env
        return

    project = f"chakra-qa-enva-{uuid.uuid4().hex[:6]}"
    port = free_port()
    env = DockerComposeEnv(project_name=project, port=port, voice_engine="vosk")
    try:
        env.up(build=True, timeout=300)
        yield env
    finally:
        env.down()


@pytest.fixture(scope="session")
def pcm_fixtures() -> dict:
    dest = Path(os.getenv("TEMP") or tempfile.gettempdir()) / "chakra-hud-synthetic-speech"
    missing = [
        k
        for k in FIXTURE_KEYS
        if not (dest / f"{k}.pcm").is_file() or not (dest / f"{k}.wav").is_file()
    ]
    if missing:
        if os.name == "nt":
            res = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(TESTS_DIR / "voice-fixtures.ps1"),
                    "-Destination",
                    str(dest),
                ],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                timeout=60,
            )
            if res.returncode != 0:
                raise RuntimeError(f"voice-fixtures.ps1 failed:\n{res.stdout}\n{res.stderr}")
        else:
            phrases = {
                "room": "Please turn the light on",
                "unaddressed": "mark this frame",
                "start": "Chakra start procedure",
                "frame": "Chakra mark this frame ascending colon six millimeters",
                "correct": "Chakra correct size to sixteen",
                "confirm": "Chakra confirm finding",
                "history": "Chakra check prior pathology",
                "end": "Chakra end procedure",
                "close": "Chakra confirm close",
            }
            for k in missing:
                synthesize_sapi_pcm(phrases[k], dest, stem=k)
    out: dict[str, Path] = {"dir": dest}
    for k in FIXTURE_KEYS:
        out[k] = dest / f"{k}.pcm"
        out[f"{k}_wav"] = dest / f"{k}.wav"
    return out


# --- Pytest QA Results JSON Aggregation Hook ---

_QA_RESULTS: dict[str, dict] = {}
_VERDICT_PRIORITY = {
    "Fail": 4,
    "Blocked": 3,
    "Automated Proxy + Manual Sign-off": 2,
    "Pass": 1,
}


def _merge_qa_entry(prev: dict | None, curr: dict) -> dict:
    if not prev:
        return dict(curr)
    prev_prio = _VERDICT_PRIORITY.get(prev.get("result", ""), 0)
    curr_prio = _VERDICT_PRIORITY.get(curr.get("result", ""), 0)
    winner = dict(prev) if prev_prio > curr_prio else dict(curr)
    if prev.get("manual_proxy") or curr.get("manual_proxy"):
        winner["manual_proxy"] = True
        if winner.get("result") == "Pass":
            winner["result"] = "Automated Proxy + Manual Sign-off"
    return winner


def pytest_addoption(parser):
    parser.addoption(
        "--qa-json",
        action="store",
        default=None,
        help="Path to write/merge per-Test-ID JSON results.",
    )


def pytest_configure(config):
    config.addinivalue_line("markers", "test_ids(*ids): Map test item to CHAKRA Test Plan IDs.")
    config.addinivalue_line("markers", "env_a: Requires Docker Env A.")
    config.addinivalue_line("markers", "env_b: Requires local Vosk Env B.")
    config.addinivalue_line("markers", "env_c: Requires local PocketSphinx Env C.")
    config.addinivalue_line("markers", "slow: Long-running test.")
    config.addinivalue_line("markers", "manual_proxy: Automated proxy requiring manual sign-off.")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    marker = item.get_closest_marker("test_ids")
    if not marker:
        return

    # Record setup errors/skips, call outcomes, and ignore teardown unless teardown fails on passed call
    if rep.when == "setup" and rep.outcome == "passed":
        return
    if rep.when == "teardown" and rep.outcome == "passed":
        return

    manual_proxy = bool(item.get_closest_marker("manual_proxy")) or any(
        k == "manual_proxy" and v for k, v in item.user_properties
    )
    verdict = "Pass" if rep.outcome == "passed" else ("Blocked" if rep.outcome == "skipped" else "Fail")
    if verdict == "Pass" and manual_proxy:
        verdict = "Automated Proxy + Manual Sign-off"

    err_text = ""
    if rep.failed:
        err_text = str(rep.longrepr)[:1200]

    for tid in marker.args:
        entry = {
            "id": tid,
            "result": verdict,
            "nodeid": item.nodeid,
            "duration_s": round(float(rep.duration), 4),
            "manual_proxy": manual_proxy,
            "error": err_text,
        }
        _QA_RESULTS[tid] = _merge_qa_entry(_QA_RESULTS.get(tid), entry)


def pytest_sessionfinish(session, exitstatus):
    out_opt = session.config.getoption("--qa-json") or os.getenv("CHAKRA_QA_RESULTS_JSON")
    if not out_opt or not _QA_RESULTS:
        return
    out_path = Path(out_opt)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    existing: dict = {}
    if out_path.is_file():
        try:
            existing = json.loads(out_path.read_text(encoding="utf-8"))
        except Exception:
            existing = {}
    for tid, entry in _QA_RESULTS.items():
        existing[tid] = _merge_qa_entry(existing.get(tid), entry)
    out_path.write_text(json.dumps(existing, indent=2, sort_keys=True), encoding="utf-8")
