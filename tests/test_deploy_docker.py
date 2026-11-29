"""Automated Deployment & Docker tests (DEP-01..10) and Docker Engine Swap (E2E-04)."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import requests
from playwright.sync_api import sync_playwright

from conftest import (
    REPO_ROOT,
    DockerComposeEnv,
    ensure_port_free,
    free_port,
    synthesize_sapi_pcm,
    wait_health,
)

DEP_PROJECT = "chakra-qa-dep"


@pytest.fixture(scope="module")
def dep_default_stack():
    """Start immutable Docker Compose stack on default port 4183 and always tear down cleanly."""
    assert not (REPO_ROOT / ".env").exists(), ".env must not exist for cold default test"
    ensure_port_free(4183)

    env = DockerComposeEnv(project_name=DEP_PROJECT, port=4183, voice_engine=None)
    try:
        res = env.up(build=True, timeout=300)
        env.build_output = (res.stdout or "") + (res.stderr or "")
        yield env
    finally:
        env.down()
        ensure_port_free(4183)


@pytest.mark.env_a
@pytest.mark.test_ids("DEP-01")
def test_dep_01_cold_compose_build(dep_default_stack):
    """DEP-01: Cold docker compose up --build with no .env builds multi-stage image and logs ready."""
    assert not (REPO_ROOT / ".env").exists()
    build_out = getattr(dep_default_stack, "build_output", "")
    dockerfile_text = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "node:24-alpine" in dockerfile_text and "python:3.11-slim" in dockerfile_text
    assert "node:24-alpine" in build_out or "python:3.11-slim" in build_out or "hud" in build_out
    logs = dep_default_stack.logs()
    assert "CHAKRA ready at http://0.0.0.0:8080" in logs, logs


@pytest.mark.env_a
@pytest.mark.test_ids("DEP-02")
def test_dep_02_main_screen_and_no_console_errors(dep_default_stack):
    """DEP-02: Main screen serves at 127.0.0.1:4183 with Setup phase and zero console/page errors."""
    console_errors: list[str] = []
    page_errors: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1280, "height": 800})
        page = ctx.new_page()
        page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.goto(dep_default_stack.base_url, wait_until="networkidle")
        assert page.title() == "CHAKRA • Procedure workspace"
        assert page.get_by_role("heading", name="Session setup").is_visible()
        assert page.locator('nav[aria-label="Procedure stages"]').is_visible()
        ctx.close()
        browser.close()
    assert console_errors == [], console_errors
    assert page_errors == [], page_errors


@pytest.mark.test_ids("DEP-03")
def test_dep_03_no_env_and_no_keys():
    """DEP-03: No .env needed; .env.example contains only HUD_PORT, HOST, PORT, VOICE_ENGINE."""
    assert not (REPO_ROOT / ".env").exists()
    example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    keys = {
        line.split("=", 1)[0].strip()
        for line in example.splitlines()
        if line.strip() and not line.strip().startswith("#") and "=" in line
    }
    assert keys == {"HUD_PORT", "HOST", "PORT", "VOICE_ENGINE"}, keys


@pytest.mark.env_a
@pytest.mark.test_ids("DEP-04")
def test_dep_04_vosk_model_ships_in_image(dep_default_stack):
    """DEP-04: Vosk Indian-English model files are bundled inside container image."""
    res = dep_default_stack.exec("ls", "-R", "/app/server/vosk-model-small-en-in-0.4")
    listing = res.stdout
    for expected_file in ("final.mdl", "Gr.fst", "HCLr.fst", "final.ie", "model.conf"):
        assert expected_file in listing, f"Missing {expected_file} in model dir"


@pytest.mark.env_a
@pytest.mark.test_ids("DEP-05")
def test_dep_05_vosk_loads_in_container(dep_default_stack):
    """DEP-05: Container loads Vosk cleanly without fallback warning and reports offlineVoice: true."""
    logs = dep_default_stack.logs()
    assert "Vosk unavailable" not in logs, logs
    health = requests.get(f"{dep_default_stack.base_url}/api/health", timeout=5).json()
    assert health["offlineVoice"] is True
    assert health["localReadback"] is True


@pytest.mark.env_a
@pytest.mark.test_ids("DEP-07")
def test_dep_07_non_root_uid_65534(dep_default_stack):
    """DEP-07: Container executes as non-root uid 65534 / gid 65534."""
    res = dep_default_stack.exec("id")
    assert "uid=65534" in res.stdout, res.stdout
    assert "gid=65534" in res.stdout, res.stdout


@pytest.mark.env_a
@pytest.mark.test_ids("DEP-10")
def test_dep_10_notice_and_footer_credit(dep_default_stack):
    """DEP-10: NOTICE.txt shipped in /app/dist/NOTICE.txt and footer credit opens Polyp.jpeg CC BY 2.5."""
    res = dep_default_stack.exec("cat", "/app/dist/NOTICE.txt")
    assert "Polyp.jpeg" in res.stdout
    assert "Stephen Holland, M.D." in res.stdout
    assert "creativecommons.org/licenses/by/2.5/" in res.stdout

    http_notice = requests.get(f"{dep_default_stack.base_url}/NOTICE.txt", timeout=5)
    assert http_notice.status_code == 200
    assert "Polyp.jpeg" in http_notice.text

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(dep_default_stack.base_url, wait_until="networkidle")
        page.get_by_role("button", name="Media credit & privacy").click()
        assert page.get_by_text("Polyp.jpeg", exact=False).is_visible()
        assert page.get_by_text("CC BY 2.5", exact=False).is_visible()
        browser.close()


@pytest.mark.env_a
@pytest.mark.test_ids("DEP-08")
def test_dep_08_missing_model_pocketsphinx_fallback(dep_default_stack, tmp_path, pcm_fixtures):
    """DEP-08: Removing Vosk model in overlay image triggers PocketSphinx fallback and 200 recognize."""
    cid_res = dep_default_stack.run(["ps", "-q", "hud"])
    cid = cid_res.stdout.strip().splitlines()[0]
    img_res = subprocess.run(
        ["docker", "inspect", "--format", "{{.Config.Image}}", cid],
        capture_output=True,
        text=True,
        check=True,
    )
    base_image = img_res.stdout.strip()

    ctx_dir = tmp_path / "dep08_ctx"
    ctx_dir.mkdir(parents=True, exist_ok=True)
    test_image = "chakra-qa-dep08-test"
    test_container = "chakra-qa-dep08-c"
    dockerfile = (
        f"FROM {base_image}\n"
        "USER root\n"
        "RUN rm -rf /app/server/vosk-model-small-en-in-0.4\n"
        "USER 65534:65534\n"
    )

    port = free_port()
    try:
        subprocess.run(["docker", "rm", "-f", test_container], capture_output=True, check=False)
        subprocess.run(
            ["docker", "build", "-t", test_image, "-f", "-", str(ctx_dir)],
            input=dockerfile,
            text=True,
            capture_output=True,
            check=True,
            timeout=120,
        )
        subprocess.run(
            [
                "docker",
                "run",
                "-d",
                "--name",
                test_container,
                "-p",
                f"127.0.0.1:{port}:8080",
                "-e",
                "VOICE_ENGINE=vosk",
                test_image,
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        base_url = f"http://127.0.0.1:{port}"
        wait_health(base_url, timeout=30.0)
        logs_res = subprocess.run(
            ["docker", "logs", test_container],
            capture_output=True,
            text=True,
            check=True,
        )
        combined_logs = (logs_res.stdout or "") + (logs_res.stderr or "")
        assert "Vosk unavailable, using PocketSphinx fallback" in combined_logs, combined_logs

        rec = requests.post(
            f"{base_url}/api/recognize",
            data=pcm_fixtures["start"].read_bytes(),
            headers={"Content-Type": "application/octet-stream"},
            timeout=10,
        )
        assert rec.status_code == 200
        assert rec.json() == {"text": "chakra start procedure", "uncertain": False}
    finally:
        subprocess.run(["docker", "rm", "-f", test_container], capture_output=True, check=False)
        subprocess.run(["docker", "rmi", "-f", test_image], capture_output=True, check=False)


@pytest.mark.env_a
@pytest.mark.test_ids("DEP-06")
def test_dep_06_custom_hud_port():
    """DEP-06: HUD_PORT=5000 exposes app on 127.0.0.1:5000 in its own isolated Compose project."""
    ensure_port_free(5000)
    env06 = DockerComposeEnv(project_name="chakra-qa-dep06", port=5000, voice_engine=None)

    try:
        env06.up(build=True, env_overrides={"HUD_PORT": "5000"}, timeout=300)
        port_map = env06.run(["port", "hud", "8080"]).stdout.strip()
        assert port_map == "127.0.0.1:5000", port_map
        health = requests.get("http://127.0.0.1:5000/api/health", timeout=5)
        assert health.status_code == 200
        home = requests.get("http://127.0.0.1:5000/", timeout=5)
        assert home.status_code == 200
        assert "CHAKRA • Procedure workspace" in home.content.decode("utf-8")
    finally:
        env06.down()
        ensure_port_free(5000)


@pytest.mark.env_a
@pytest.mark.test_ids("DEP-09", "E2E-04")
def test_dep_09_and_e2e_04_voice_engine_switch(tmp_path, pcm_fixtures):
    """DEP-09 & E2E-04: Toggling VOICE_ENGINE between vosk and pocketsphinx switches container recognizer."""
    port = free_port()
    env09 = DockerComposeEnv(project_name="chakra-qa-dep09", port=port, voice_engine="vosk")
    start_pcm = pcm_fixtures["start"].read_bytes()
    oog_pcm = synthesize_sapi_pcm("Chakra hello world", tmp_path, stem="dep09_oog")

    try:
        # 1. Start with VOICE_ENGINE=vosk
        env09.up(build=True, env_overrides={"VOICE_ENGINE": "vosk"}, timeout=300)
        assert env09.exec("printenv", "VOICE_ENGINE").stdout.strip() == "vosk"
        assert requests.get(f"{env09.base_url}/api/health", timeout=5).status_code == 200
        r_vosk = requests.post(
            f"{env09.base_url}/api/recognize",
            data=start_pcm,
            headers={"Content-Type": "application/octet-stream"},
            timeout=10,
        )
        assert r_vosk.status_code == 200
        assert r_vosk.json() == {"text": "chakra start procedure", "uncertain": False}

        # 2. Switch to VOICE_ENGINE=pocketsphinx
        env09.up(build=False, env_overrides={"VOICE_ENGINE": "pocketsphinx"}, timeout=120)
        assert env09.exec("printenv", "VOICE_ENGINE").stdout.strip() == "pocketsphinx"
        assert requests.get(f"{env09.base_url}/api/health", timeout=5).status_code == 200
        r_ps = requests.post(
            f"{env09.base_url}/api/recognize",
            data=start_pcm,
            headers={"Content-Type": "application/octet-stream"},
            timeout=10,
        )
        assert r_ps.status_code == 200
        assert r_ps.json() == {"text": "chakra start procedure", "uncertain": False}

        # Bounded JSGF grammar cannot return out-of-grammar words 'hello' or 'world'
        r_oog = requests.post(
            f"{env09.base_url}/api/recognize",
            data=oog_pcm,
            headers={"Content-Type": "application/octet-stream"},
            timeout=10,
        )
        assert r_oog.status_code == 200
        oog_text = r_oog.json()["text"]
        assert "hello" not in oog_text and "world" not in oog_text, oog_text
    finally:
        env09.down()
        ensure_port_free(port)
