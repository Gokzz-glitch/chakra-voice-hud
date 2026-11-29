"""Automated Backend API tests (API-01..22) across Env B (host) and Env A (Docker)."""
from __future__ import annotations

import http.client
import json
import os
import socket
import threading
import time
import urllib.parse
from pathlib import Path

import pytest
import requests

from conftest import REPO_ROOT, make_silence


def _raw_http_post_incomplete(
    host: str,
    port: int,
    path: str,
    declared_len: int,
    payload: bytes,
    half_close: bool,
    recv_timeout: float = 15.0,
) -> tuple[int, dict[str, str], bytes]:
    with socket.create_connection((host, port), timeout=recv_timeout) as sock:
        sock.settimeout(recv_timeout)
        req = (
            f"POST {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            f"Content-Type: application/octet-stream\r\n"
            f"Content-Length: {declared_len}\r\n"
            f"Connection: close\r\n"
            f"\r\n"
        ).encode("ascii")
        sock.sendall(req + payload)
        if half_close:
            sock.shutdown(socket.SHUT_WR)
        buf = bytearray()
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            buf.extend(chunk)
    head_raw, _, body = bytes(buf).partition(b"\r\n\r\n")
    lines = head_raw.decode("iso-8859-1").split("\r\n")
    status_code = int(lines[0].split(" ", 2)[1])
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    return status_code, headers, body


@pytest.mark.test_ids("API-01")
def test_api_01_health_payload(server_env_b):
    resp = requests.get(f"{server_env_b['base_url']}/api/health", timeout=5)
    assert resp.status_code == 200
    assert resp.headers.get("Cache-Control") == "no-store"
    assert resp.json() == {
        "service": "CHAKRA Voice HUD",
        "offlineVoice": True,
        "localReadback": False,
        "fixture": "synthetic",
    }


@pytest.mark.test_ids("API-02")
def test_api_02_static_ui_and_cache_control(server_env_b):
    base = server_env_b["base_url"]
    home = requests.get(f"{base}/", timeout=5)
    assert home.status_code == 200
    assert "text/html" in home.headers.get("Content-Type", "")
    assert "CHAKRA • Procedure workspace" in home.content.decode("utf-8")

    health = requests.get(f"{base}/api/health", timeout=5)
    assert health.headers.get("Cache-Control") == "no-store"

    err = requests.post(f"{base}/api/foo", timeout=5)
    assert err.headers.get("Cache-Control") == "no-store"


@pytest.mark.test_ids("API-03")
def test_api_03_directory_listing_blocked(server_env_b):
    base = server_env_b["base_url"]
    for path in ("/server/", "/media/", "/assets/"):
        resp = requests.get(f"{base}{path}", timeout=5)
        assert resp.status_code == 404, (path, resp.status_code)


@pytest.mark.test_ids("API-04")
def test_api_04_unknown_post_route(server_env_b):
    resp = requests.post(f"{server_env_b['base_url']}/api/foo", timeout=5)
    assert resp.status_code == 404
    assert resp.json() == {"error": "Unknown route"}


@pytest.mark.test_ids("API-05")
def test_api_05_recognize_wrong_content_type(server_env_b):
    resp = requests.post(
        f"{server_env_b['base_url']}/api/recognize",
        data=b"\x00" * 3200,
        headers={"Content-Type": "text/plain"},
        timeout=5,
    )
    assert resp.status_code == 415
    assert resp.json() == {"error": "Unsupported media type"}


@pytest.mark.parametrize(
    "size,expected_status,expected_body",
    [
        pytest.param(3200, 200, None, marks=pytest.mark.test_ids("API-06"), id="API-06_min_3200"),
        pytest.param(3198, 400, {"error": "Invalid request size"}, marks=pytest.mark.test_ids("API-07"), id="API-07_below_3198"),
        pytest.param(3201, 400, {"error": "Invalid request size"}, marks=pytest.mark.test_ids("API-08"), id="API-08_odd_3201"),
        pytest.param(384000, 200, None, marks=pytest.mark.test_ids("API-09"), id="API-09_max_384000"),
        pytest.param(384002, 400, {"error": "Invalid request size"}, marks=pytest.mark.test_ids("API-10"), id="API-10_above_384002"),
    ],
)
def test_api_06_to_10_recognize_size_bounds(server_env_b, size, expected_status, expected_body):
    if size > 384000:
        # app.py rejects Content-Length > 384000 immediately before reading body, which causes
        # Windows loopback TCP RST if a 384 KB body is pushed simultaneously. Send headers + 4 KB.
        status_code, _headers, body = _raw_http_post_incomplete(
            "127.0.0.1",
            server_env_b["port"],
            "/api/recognize",
            size,
            b"\x00" * 4096,
            half_close=True,
            recv_timeout=10.0,
        )
        data = json.loads(body.decode("utf-8"))
    else:
        resp = requests.post(
            f"{server_env_b['base_url']}/api/recognize",
            data=b"\x00" * size,
            headers={"Content-Type": "application/octet-stream"},
            timeout=15,
        )
        status_code = resp.status_code
        data = resp.json()
    assert status_code == expected_status
    if expected_status == 200:
        assert set(data.keys()) == {"text", "uncertain"}
        assert isinstance(data["text"], str)
        assert isinstance(data["uncertain"], bool)
    else:
        assert data == expected_body


@pytest.mark.test_ids("API-11")
def test_api_11_recognize_incomplete_and_timeout(server_env_b):
    port = server_env_b["port"]
    # Half-close after 100 of 3200 bytes -> 400 Incomplete request
    status_inc, headers_inc, body_inc = _raw_http_post_incomplete(
        "127.0.0.1", port, "/api/recognize", 3200, b"\x00" * 100, half_close=True, recv_timeout=5.0
    )
    assert status_inc == 400
    assert headers_inc.get("cache-control") == "no-store"
    assert json.loads(body_inc.decode("utf-8")) == {"error": "Incomplete request"}

    # Keep socket open -> 408 Request timed out (~10s)
    t0 = time.monotonic()
    status_to, headers_to, body_to = _raw_http_post_incomplete(
        "127.0.0.1", port, "/api/recognize", 3200, b"\x00" * 100, half_close=False, recv_timeout=15.0
    )
    dt = time.monotonic() - t0
    assert status_to == 408
    assert headers_to.get("cache-control") == "no-store"
    assert json.loads(body_to.decode("utf-8")) == {"error": "Request timed out"}
    assert dt >= 9.0


@pytest.mark.test_ids("API-12")
def test_api_12_recognize_concurrency_cap(server_env_b):
    port = server_env_b["port"]
    payload = make_silence(12000)  # 384000 bytes (~1.1s in Vosk)
    assert len(payload) == 384000
    barrier = threading.Barrier(3)
    results: list[tuple[int, dict]] = []
    lock = threading.Lock()

    def worker():
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
        conn.connect()
        try:
            barrier.wait(timeout=10)
            conn.request(
                "POST",
                "/api/recognize",
                body=payload,
                headers={"Content-Type": "application/octet-stream"},
            )
            resp = conn.getresponse()
            body = json.loads(resp.read().decode("utf-8"))
            with lock:
                results.append((resp.status, body))
        finally:
            conn.close()

    threads = [threading.Thread(target=worker) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=25)

    assert len(results) == 3
    statuses = sorted(r[0] for r in results)
    assert statuses == [200, 200, 503], results
    busy = [r[1] for r in results if r[0] == 503]
    assert busy == [{"error": "Voice service busy. Please repeat."}]


@pytest.mark.test_ids("API-13")
def test_api_13_readback_wrong_content_type(server_env_b):
    resp = requests.post(
        f"{server_env_b['base_url']}/api/readback",
        data=b"ascending colon six",
        headers={"Content-Type": "application/octet-stream"},
        timeout=5,
    )
    assert resp.status_code == 415
    assert resp.json() == {"error": "Unsupported media type"}


def _assert_readback_size_bounds(base: str, expected_valid: int) -> None:
    r0 = requests.post(
        f"{base}/api/readback", data=b"", headers={"Content-Type": "text/plain"}, timeout=10
    )
    assert r0.status_code == 400 and r0.json() == {"error": "Invalid request size"}

    r1 = requests.post(
        f"{base}/api/readback", data=b"a", headers={"Content-Type": "text/plain"}, timeout=10
    )
    assert r1.status_code == expected_valid

    r4096 = requests.post(
        f"{base}/api/readback",
        data=b"a" * 4096,
        headers={"Content-Type": "text/plain"},
        timeout=15,
    )
    assert r4096.status_code == expected_valid

    r4097 = requests.post(
        f"{base}/api/readback",
        data=b"a" * 4097,
        headers={"Content-Type": "text/plain"},
        timeout=10,
    )
    assert r4097.status_code == 400 and r4097.json() == {"error": "Invalid request size"}


@pytest.mark.test_ids("API-14")
def test_api_14_readback_size_bounds_env_b(server_env_b):
    _assert_readback_size_bounds(server_env_b["base_url"], 503)


@pytest.mark.env_a
@pytest.mark.test_ids("API-14")
def test_api_14_readback_size_bounds_env_a(docker_env_a):
    _assert_readback_size_bounds(docker_env_a.base_url, 200)


@pytest.mark.test_ids("API-15")
def test_api_15_readback_no_tts_present(server_env_b):
    health = requests.get(f"{server_env_b['base_url']}/api/health", timeout=5).json()
    assert health["localReadback"] is False

    resp = requests.post(
        f"{server_env_b['base_url']}/api/readback",
        data=b"ascending colon six",
        headers={"Content-Type": "text/plain"},
        timeout=5,
    )
    assert resp.status_code == 503
    assert resp.json() == {"error": "Read-back unavailable"}


@pytest.mark.env_a
@pytest.mark.test_ids("API-16")
def test_api_16_readback_success_docker(docker_env_a):
    health = requests.get(f"{docker_env_a.base_url}/api/health", timeout=5).json()
    assert health["localReadback"] is True

    resp = requests.post(
        f"{docker_env_a.base_url}/api/readback",
        data=b"ascending colon six",
        headers={"Content-Type": "text/plain"},
        timeout=15,
    )
    assert resp.status_code == 200
    assert resp.headers.get("Content-Type") == "audio/wav"
    assert resp.headers.get("Cache-Control") == "no-store"
    assert resp.content[:4] == b"RIFF"
    assert resp.content[8:12] == b"WAVE"
    assert len(resp.content) > 44


@pytest.mark.env_a
@pytest.mark.test_ids("API-17")
def test_api_17_readback_concurrency_cap(docker_env_a):
    parsed = urllib.parse.urlparse(docker_env_a.base_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 4183
    payload = (b"ascending colon six millimeters " * 128)[:4096]
    assert len(payload) == 4096

    barrier = threading.Barrier(3)
    results: list[tuple[int, bytes]] = []
    lock = threading.Lock()

    def worker():
        conn = http.client.HTTPConnection(host, port, timeout=20)
        conn.connect()
        try:
            barrier.wait(timeout=10)
            conn.request(
                "POST",
                "/api/readback",
                body=payload,
                headers={"Content-Type": "text/plain"},
            )
            resp = conn.getresponse()
            raw = resp.read()
            with lock:
                results.append((resp.status, raw))
        finally:
            conn.close()

    threads = [threading.Thread(target=worker) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=25)

    assert len(results) == 3
    statuses = sorted(r[0] for r in results)
    assert statuses == [200, 200, 503], [(r[0], len(r[1])) for r in results]
    busy_bodies = [json.loads(r[1].decode("utf-8")) for r in results if r[0] == 503]
    assert busy_bodies == [{"error": "Read-back unavailable"}]


@pytest.mark.env_a
@pytest.mark.test_ids("API-18")
def test_api_18_readback_bad_text(docker_env_a):
    resp = requests.post(
        f"{docker_env_a.base_url}/api/readback",
        data=b"\xff\xfe\xfd",
        headers={"Content-Type": "text/plain"},
        timeout=10,
    )
    assert resp.status_code == 400
    assert resp.json() == {"error": "Could not read back this text"}


@pytest.fixture(scope="module")
def rate_server(ensure_dist_built):
    from conftest import local_server

    with local_server(engine="vosk") as srv:
        yield srv


class TestRateLimiting:
    """Isolated server instance for API-19 -> API-21 -> API-20 so 429 never leaks."""

    @pytest.mark.test_ids("API-19")
    def test_api_19_rate_limit_on_post(self, rate_server):
        base = rate_server["base_url"]
        sess = requests.Session()
        for idx in range(30):
            r = sess.post(f"{base}/api/foo", timeout=5)
            assert r.status_code == 404, (idx, r.status_code)
        r31 = sess.post(f"{base}/api/foo", timeout=5)
        assert r31.status_code == 429
        assert r31.json() == {"error": "Too many requests. Please slow down."}

    @pytest.mark.test_ids("API-21")
    def test_api_21_get_not_rate_limited(self, rate_server):
        base = rate_server["base_url"]
        sess = requests.Session()
        for idx in range(50):
            r = sess.get(f"{base}/api/health", timeout=5)
            assert r.status_code == 200, (idx, r.status_code)

    @pytest.mark.test_ids("API-20")
    def test_api_20_rate_window_reset(self, isolated_server_factory):
        with isolated_server_factory(engine="vosk") as srv:
            base = srv["base_url"]
            sess = requests.Session()
            for idx in range(30):
                r = sess.post(f"{base}/api/foo", timeout=5)
                assert r.status_code == 404, (idx, r.status_code)
            r31 = sess.post(f"{base}/api/foo", timeout=5)
            assert r31.status_code == 429
            assert r31.json() == {"error": "Too many requests. Please slow down."}

            time.sleep(10.3)
            r_reset = sess.post(f"{base}/api/foo", timeout=5)
            assert r_reset.status_code == 404


def _snapshot_repo_tree() -> list[tuple[str, int, int]]:
    skip_dirs = {".git", ".venv", "node_modules", "evidence", "tests", "__pycache__", "graphify-out"}
    items: list[tuple[str, int, int]] = []
    for root, dirs, files in os.walk(REPO_ROOT):
        dirs[:] = sorted(d for d in dirs if d not in skip_dirs)
        for fname in sorted(files):
            if fname.endswith(".pyc"):
                continue
            fpath = Path(root) / fname
            st = fpath.stat()
            items.append((str(fpath.relative_to(REPO_ROOT)), st.st_size, st.st_mtime_ns))
    return items


@pytest.mark.env_a
@pytest.mark.test_ids("API-22")
def test_api_22_no_audio_or_records_persisted(server_env_b, docker_env_a, pcm_fixtures):
    start_pcm = pcm_fixtures["start"].read_bytes()

    # Env B host filesystem check
    before_host = _snapshot_repo_tree()
    r_b = requests.post(
        f"{server_env_b['base_url']}/api/recognize",
        data=start_pcm,
        headers={"Content-Type": "application/octet-stream"},
        timeout=10,
    )
    assert r_b.status_code == 200
    assert r_b.json()["text"] == "chakra start procedure"
    after_host = _snapshot_repo_tree()
    assert after_host == before_host

    # Env A container filesystem check
    if not docker_env_a.managed_externally:
        before_fs = docker_env_a.exec("sh", "-c", "find /app /tmp -type f | sort").stdout
        r_rec = requests.post(
            f"{docker_env_a.base_url}/api/recognize",
            data=start_pcm,
            headers={"Content-Type": "application/octet-stream"},
            timeout=10,
        )
        assert r_rec.status_code == 200
        r_rb = requests.post(
            f"{docker_env_a.base_url}/api/readback",
            data=b"ascending colon six",
            headers={"Content-Type": "text/plain"},
            timeout=10,
        )
        assert r_rb.status_code == 200
        after_fs = docker_env_a.exec("sh", "-c", "find /app /tmp -type f | sort").stdout
        assert after_fs == before_fs


def test_api_security_headers_csrf_and_readback_validation(server_env_b):
    base = server_env_b["base_url"]
    for method, path in (("GET", "/"), ("GET", "/api/health"), ("POST", "/api/foo")):
        r = requests.request(method, f"{base}{path}", timeout=5)
        assert "default-src 'self'" in (r.headers.get("Content-Security-Policy") or "")
        assert r.headers.get("X-Content-Type-Options") == "nosniff"
        assert r.headers.get("X-Frame-Options") == "DENY"
        assert r.headers.get("Referrer-Policy") == "no-referrer"
        assert r.headers.get("Cache-Control") == "no-store"

    # Cross-origin browser POST to /api/readback is rejected
    r_evil = requests.post(
        f"{base}/api/readback",
        data=b"hello",
        headers={"Content-Type": "text/plain", "Origin": "https://evil.example"},
        timeout=5,
    )
    assert r_evil.status_code == 403

    r_sec = requests.post(
        f"{base}/api/readback",
        data=b"hello",
        headers={"Content-Type": "text/plain", "Sec-Fetch-Site": "cross-site"},
        timeout=5,
    )
    assert r_sec.status_code == 403

    # Same-origin POST proceeds normally to 503 (host espeak-ng absent)
    r_same = requests.post(
        f"{base}/api/readback",
        data=b"hello",
        headers={"Content-Type": "text/plain", "Origin": base, "Sec-Fetch-Site": "same-origin"},
        timeout=5,
    )
    assert r_same.status_code == 503

    # Whitespace-only or NUL byte payloads are rejected with 400
    for bad in (b"   \t\n ", b"hello\x00world"):
        r_bad = requests.post(
            f"{base}/api/readback",
            data=bad,
            headers={"Content-Type": "text/plain"},
            timeout=5,
        )
        assert r_bad.status_code == 400


def test_api_rate_hits_eviction_and_host_notice(server_env_b):
    import sys

    sys.path.insert(0, str(REPO_ROOT / "server"))
    import app as hud_app  # noqa: E402

    with hud_app._RATE_LOCK:
        hud_app._RATE_HITS.clear()
        for idx in range(70):
            hud_app._RATE_HITS[f"198.51.100.{idx}"] = hud_app.deque([0.0])
    assert hud_app._rate_ok("203.0.113.9") is True
    with hud_app._RATE_LOCK:
        assert "198.51.100.0" not in hud_app._RATE_HITS

    r_notice = requests.get(f"{server_env_b['base_url']}/NOTICE.txt", timeout=5)
    assert r_notice.status_code == 200
    assert "Polyp.jpeg" in r_notice.text
