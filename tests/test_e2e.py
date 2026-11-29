"""Automated Judge-Path End-to-End tests (E2E-01..04)."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest
import requests
from playwright.sync_api import expect, sync_playwright

from conftest import REPO_ROOT, TESTS_DIR, build_fake_mic_wav, make_noise, mix_noise, synthesize_sapi_pcm
from test_ui_playwright import SPEECH_REC_MOCK_SCRIPT, SYNTH_SPY_SCRIPT

FAKE_MIC_ARGS = ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"]


@pytest.mark.env_a
@pytest.mark.slow
@pytest.mark.manual_proxy
@pytest.mark.test_ids("E2E-01")
def test_e2e_01_cold_docker_full_voice_loop(docker_env_a, pcm_fixtures, tmp_path, record_property):
    """E2E-01: Full voice workflow in fresh Docker container via fake mic WAV + espeak-ng read-back."""
    record_property("manual_proxy", True)
    note_pcm = synthesize_sapi_pcm("Chakra note biopsy taken", tmp_path, stem="e2e01_note")
    confirm_note_pcm = synthesize_sapi_pcm("Chakra confirm note", tmp_path, stem="e2e01_confirm_note")

    timeline = [
        (1000, pcm_fixtures["room"].read_bytes()),
        (4000, pcm_fixtures["unaddressed"].read_bytes()),
        (8000, pcm_fixtures["start"].read_bytes()),
        (15000, pcm_fixtures["frame"].read_bytes()),
        (28000, pcm_fixtures["correct"].read_bytes()),
        (42000, pcm_fixtures["confirm"].read_bytes()),
        (50000, pcm_fixtures["history"].read_bytes()),
        (59000, note_pcm),
        (68000, confirm_note_pcm),
        (75000, pcm_fixtures["end"].read_bytes()),
        (86000, pcm_fixtures["close"].read_bytes()),
    ]
    wav = build_fake_mic_wav(tmp_path / "e2e01_full_loop.wav", timeline, total_sec=94)

    with sync_playwright() as p:
        browser = p.chromium.launch(
            args=FAKE_MIC_ARGS + [
                f"--use-file-for-fake-audio-capture={wav}",
                "--autoplay-policy=no-user-gesture-required",
            ]
        )
        ctx = browser.new_context(permissions=["microphone"], viewport={"width": 1280, "height": 800})
        ctx.add_init_script("""
        Object.defineProperty(window.speechSynthesis, 'getVoices', { value: () => [] });
        window.__trackedMicTracks = [];
        const origGUM = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
        navigator.mediaDevices.getUserMedia = async (c) => {
          const s = await origGUM(c);
          window.__trackedMicTracks.push(...s.getAudioTracks());
          return s;
        };
        """)
        page = ctx.new_page()
        page_errors: list[str] = []
        page.on("pageerror", lambda e: page_errors.append(str(e)))
        events: list[tuple[str, int]] = []
        page.on(
            "response",
            lambda r: events.append((r.url.rsplit("/", 1)[1], r.status))
            if ("/api/recognize" in r.url or "/api/readback" in r.url)
            else None,
        )

        page.goto(docker_env_a.base_url, wait_until="networkidle")
        expect(page.get_by_role("button", name="Arm microphone")).to_be_enabled(timeout=15000)
        page.get_by_role("button", name="Arm microphone").click()

        expect(page.get_by_role("heading", name="Case closed")).to_be_visible(timeout=105000)
        expect(page.get_by_text("ascending colon · 16 mm", exact=True)).to_be_visible()
        expect(page.get_by_text("Note · biopsy taken", exact=True)).to_be_visible()
        expect(page.locator(".history p")).to_have_text("The 2025 pathology record says tubular adenoma.")
        assert page.locator(".saved").count() == 1
        assert page_errors == [], page_errors
        assert any(route == "readback" and st == 200 for route, st in events), events
        assert all(st == 200 for _, st in events), events

        # Microphone track must be released upon Case closed
        track_states = page.evaluate("window.__trackedMicTracks.map(t => t.readyState)")
        assert track_states and all(st == "ended" for st in track_states), track_states

        ctx.close()
        browser.close()


@pytest.mark.slow
@pytest.mark.test_ids("E2E-02")
def test_e2e_02_mic_free_guided_replay(server_env_b):
    """E2E-02: Mic-free evaluator runs Scripted replay -> Play guided demo end-to-end."""
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        ctx = browser.new_context(viewport={"width": 1365, "height": 875})
        page = ctx.new_page()
        page_errors: list[str] = []
        page.on("pageerror", lambda e: page_errors.append(str(e)))

        page.goto(server_env_b["base_url"], wait_until="networkidle")
        page.get_by_label("Input method").select_option("replay")
        page.get_by_label("Spoken read-back").uncheck()
        expect(page.get_by_role("button", name="Play guided demo")).to_be_enabled(timeout=15000)
        page.get_by_role("button", name="Play guided demo").click()

        expect(page.get_by_role("heading", name="Case closed")).to_be_visible(timeout=58000)
        expect(page.get_by_text("ascending colon · 16 mm", exact=True)).to_be_visible()
        expect(page.get_by_text("Note · biopsy taken", exact=True)).to_be_visible()
        assert page_errors == [], page_errors

        ctx.close()
        browser.close()


@pytest.mark.slow
@pytest.mark.manual_proxy
@pytest.mark.test_ids("E2E-03")
def test_e2e_03_error_recovery_mumble_and_mic_disconnect(server_env_b, pcm_fixtures, tmp_path, record_property):
    """E2E-03: Mumbled low-confidence command + mic unplug during active finding preserve draft and recover cleanly."""
    record_property("manual_proxy", True)
    mumble_pcm = mix_noise(pcm_fixtures["confirm"].read_bytes(), scale=0.35, amplitude=1800, seed=11)
    timeline = [
        (800, pcm_fixtures["start"].read_bytes()),
        (6500, pcm_fixtures["frame"].read_bytes()),
        (13500, mumble_pcm),
    ]
    wav = build_fake_mic_wav(tmp_path / "e2e03_recovery.wav", timeline, total_sec=24)

    with sync_playwright() as p:
        browser = p.chromium.launch(
            args=FAKE_MIC_ARGS + [
                f"--use-file-for-fake-audio-capture={wav}",
                "--autoplay-policy=no-user-gesture-required",
            ]
        )
        ctx = browser.new_context(permissions=["microphone"], viewport={"width": 1280, "height": 800})
        ctx.add_init_script("""
        window.__micTracks = [];
        const origGUM = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
        navigator.mediaDevices.getUserMedia = async (c) => {
          const s = await origGUM(c);
          window.__micTracks.push(...s.getAudioTracks());
          return s;
        };
        """)
        page = ctx.new_page()
        page_errors: list[str] = []
        page.on("pageerror", lambda e: page_errors.append(str(e)))
        recognize_events: list[tuple[int, dict]] = []

        def _on_resp(resp):
            if resp.url.endswith("/api/recognize"):
                try:
                    recognize_events.append((resp.status, resp.json()))
                except Exception:
                    recognize_events.append((resp.status, {}))

        page.on("response", _on_resp)

        page.goto(server_env_b["base_url"], wait_until="networkidle")
        page.get_by_label("Spoken read-back").uncheck()
        expect(page.get_by_role("button", name="Arm microphone")).to_be_enabled(timeout=15000)
        page.get_by_role("button", name="Arm microphone").click()

        expect(page.get_by_role("heading", name="Procedure workspace")).to_be_visible(timeout=12000)
        expect(page.get_by_alt_text("Pending original frame")).to_be_visible(timeout=12000)
        pending_src = page.get_by_alt_text("Pending original frame").get_attribute("src")

        # Wait deterministically for the 3rd /api/recognize (mumble_pcm) response without confirming or crashing
        deadline = time.monotonic() + 18.0
        while time.monotonic() < deadline and len(recognize_events) < 3:
            page.wait_for_timeout(150)
        assert len(recognize_events) >= 3, f"Expected 3 /api/recognize calls (start, frame, mumble), got {recognize_events}"
        assert recognize_events[2][0] == 200 and recognize_events[2][1].get("uncertain") is True, recognize_events[2]
        assert page.locator(".saved").count() == 0
        expect(page.get_by_alt_text("Pending original frame")).to_have_attribute("src", pending_src or "")

        # Simulate mic unplug and reconnect
        page.evaluate("window.__micTracks[window.__micTracks.length - 1].onended()")
        expect(page.locator(".notice")).to_contain_text("Microphone disconnected. Draft preserved.")
        page.get_by_role("button", name="Reconnect microphone · staff").click()
        expect(page.locator(".reply-top .state")).to_have_text("Listening", timeout=8000)
        expect(page.get_by_alt_text("Pending original frame")).to_have_attribute("src", pending_src or "")
        assert page_errors == [], page_errors

        ctx.close()
        browser.close()

    # Also verify existing standalone browser speech-adapter fault injection recovery.py against Env B
    import subprocess

    res = subprocess.run(
        [sys.executable, str(TESTS_DIR / "recovery.py"), "--base", server_env_b["base_url"], "--evidence", str(tmp_path / "rec_ev")],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert res.returncode == 0, res.stderr
    rec_json = json.loads((tmp_path / "rec_ev" / "recovery.json").read_text(encoding="utf-8"))
    assert rec_json["result"] == "pass"


@pytest.mark.test_ids("E2E-04")
def test_e2e_04_local_engine_swap_vosk_pocketsphinx(server_env_b, server_env_c, pcm_fixtures):
    """E2E-04 (Host Env B <-> Env C complement to Docker test_dep_09_and_e2e_04): both engines serve recognize 200."""
    start_pcm = pcm_fixtures["start"].read_bytes()
    r_b = requests.post(
        f"{server_env_b['base_url']}/api/recognize",
        data=start_pcm,
        headers={"Content-Type": "application/octet-stream"},
        timeout=10,
    )
    r_c = requests.post(
        f"{server_env_c['base_url']}/api/recognize",
        data=start_pcm,
        headers={"Content-Type": "application/octet-stream"},
        timeout=10,
    )
    assert r_b.status_code == 200 and r_b.json() == {"text": "chakra start procedure", "uncertain": False}
    assert r_c.status_code == 200 and r_c.json() == {"text": "chakra start procedure", "uncertain": False}


def test_e2e_05_hardened_recovery_and_export(server_env_b, pcm_fixtures, tmp_path):
    """End-to-end hardened workflow: uncertain bookmark, mic drop state precedence, undo, and review export."""
    with sync_playwright() as p:
        browser = p.chromium.launch(args=FAKE_MIC_ARGS + ["--autoplay-policy=no-user-gesture-required"])
        ctx = browser.new_context(viewport={"width": 1280, "height": 800})
        ctx.add_init_script(SPEECH_REC_MOCK_SCRIPT + SYNTH_SPY_SCRIPT)
        page = ctx.new_page()
        page.goto(server_env_b["base_url"], wait_until="networkidle")
        page.get_by_label("Input method").select_option("browser")
        page.get_by_label("Spoken read-back").uncheck()
        page.get_by_role("button", name="Arm microphone").click()
        expect(page.get_by_text("Listening for start")).to_be_visible()

        page.evaluate("window.__rec.emit('Chakra start procedure')")
        page.evaluate("window.__rec.emit('Chakra bookmark frame ascending colon six', 0.35)")
        expect(page.locator(".reply-top .state")).to_have_text("Needs clarification")
        page.evaluate("window.__rec.onerror({ error: 'network' })")
        expect(page.locator(".reply-top .state")).to_have_text("Mic off")
        page.get_by_role("button", name="Reconnect microphone · staff").click()
        page.evaluate("window.__rec.emit('Chakra site caecum')")
        page.evaluate("window.__rec.emit('Chakra size six point five')")
        page.evaluate("window.__rec.emit('Chakra confirm finding')")
        expect(page.locator(".saved strong")).to_have_text("cecum · 6.5 mm")
        page.evaluate("window.__rec.emit('Chakra note: biopsy clear.')")
        expect(page.locator('p[role="status"]')).to_have_text("biopsy clear. Say Chakra, confirm note.")
        page.evaluate("window.__rec.emit('Chakra confirm note')")
        page.evaluate("window.__rec.emit('Chakra end procedure')")
        with page.expect_download() as dl:
            page.get_by_role("button", name="Export JSON (FHIR)").click()
        dl_path = tmp_path / dl.value.suggested_filename
        dl.value.save_as(str(dl_path))
        exported = json.loads(dl_path.read_text(encoding="utf-8"))
        assert exported["resourceType"] == "Bundle"
        assert exported["findings"][0]["site"] == "cecum"
        assert exported["findings"][0]["sizeMm"] == 6.5
        ctx.close()
        browser.close()
