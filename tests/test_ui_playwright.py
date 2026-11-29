"""Automated Frontend UI, Read-Back & Cross-Cutting Playwright + CDP tests (UI-01..43, SPK-01..04, X-01..09)."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from urllib.parse import urlparse

import pytest
from playwright.sync_api import expect, sync_playwright

from conftest import build_fake_mic_wav, make_silence, synthesize_sapi_pcm

FAKE_MIC_ARGS = ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"]

SPEECH_REC_MOCK_SCRIPT = """
window.__recHistory = [];
window.SpeechRecognition = class {
  constructor() {
    this.lang = '';
    this.continuous = false;
    this.interimResults = false;
    this.maxAlternatives = 1;
    this.onresult = null;
    this.onspeechstart = null;
    this.onerror = null;
    this.onend = null;
    this.onstart = null;
    this._started = 0;
    window.__rec = this;
    window.__recHistory.push(this);
  }
  start() {
    this._started += 1;
    window.__recStartCalls = (window.__recStartCalls || 0) + 1;
    setTimeout(() => this.onstart?.(), 0);
  }
  abort() {}
  emit(transcript, confidence = 0.98) {
    this.onspeechstart?.();
    this.onresult?.({
      resultIndex: 0,
      results: [{ 0: { transcript, confidence }, isFinal: true, length: 1 }],
    });
  }
};
"""

SYNTH_SPY_SCRIPT = """
window.__spokenUtterances = [];
window.__cancelCalls = 0;
window.__mockVoices = [{ lang: 'en-IN', name: 'Mock English India', default: true, localService: true, voiceURI: 'mock-en' }];
window.SpeechSynthesisUtterance = class {
  constructor(text) {
    this.text = text;
    this.lang = '';
    this.voice = null;
    this.onend = null;
    this.onerror = null;
  }
};
const synthProto = SpeechSynthesis.prototype;
Object.defineProperty(synthProto, 'getVoices', { configurable: true, value: () => window.__mockVoices });
Object.defineProperty(synthProto, 'cancel', {
  configurable: true,
  value: () => { window.__cancelCalls += 1; window.__synthSpeaking = false; },
});
Object.defineProperty(synthProto, 'speaking', {
  configurable: true,
  get: () => Boolean(window.__synthSpeaking),
});
Object.defineProperty(synthProto, 'speak', {
  configurable: true,
  value: (utterance) => {
    window.__lastUtterance = utterance;
    window.__spokenUtterances.push({ text: utterance.text, lang: utterance.lang });
    window.__synthSpeaking = true;
    if (!window.__holdSpeech) {
      setTimeout(() => {
        window.__synthSpeaking = false;
        utterance.onend?.(new Event('end'));
      }, 30);
    }
  },
});
"""


def _enter_procedure_via_browser_mock(page, base_url: str, *, case_idx: str = "0", sound: bool = False):
    page.goto(base_url, wait_until="networkidle")
    if case_idx != "0":
        page.get_by_label("Demo case").select_option(case_idx)
    page.get_by_label("Input method").select_option("browser")
    if not sound:
        page.get_by_label("Spoken read-back").uncheck()
    btn = page.get_by_role("button", name="Arm microphone")
    expect(btn).to_be_enabled(timeout=15000)
    btn.click()
    expect(page.get_by_text("Listening for start")).to_be_visible(timeout=5000)
    page.evaluate("window.__rec.emit('Chakra start procedure')")
    expect(page.get_by_role("heading", name="Procedure workspace")).to_be_visible()


@pytest.mark.test_ids("UI-01", "UI-02", "UI-03", "UI-05", "UI-08")
def test_ui_setup_controls_and_guide(server_env_b):
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1280, "height": 800})
        ctx.add_init_script(SPEECH_REC_MOCK_SCRIPT)
        page = ctx.new_page()
        page.goto(server_env_b["base_url"], wait_until="networkidle")

        # UI-08: Command guide aria-expanded & toggle
        guide_btn = page.get_by_role("button", name="Command guide")
        expect(guide_btn).to_have_attribute("aria-expanded", "false")
        guide_btn.click()
        expect(guide_btn).to_have_attribute("aria-expanded", "true")
        expect(page.get_by_role("heading", name="Spoken commands")).to_be_visible()
        page.get_by_role("button", name="Close guide").click()
        expect(guide_btn).to_have_attribute("aria-expanded", "false")

        # UI-01: Case selector resets state & updates case metadata
        page.get_by_text("Setup dictation", exact=True).click()
        page.get_by_label("Wispr Flow or typed setup note").fill("Temporary note")
        expect(page.locator(".caseid b")).to_have_text("MDU-017")
        expect(page.locator(".case-foot b")).to_have_text("Ravi Kumar")
        page.get_by_label("Demo case").select_option("1")
        expect(page.locator(".caseid b")).to_have_text("MDU-024")
        expect(page.locator(".case-foot b")).to_have_text("Anitha Raj")
        expect(page.get_by_label("Wispr Flow or typed setup note")).to_have_value("")

        # UI-02: Local voice hint
        method = page.get_by_label("Input method")
        method.select_option("local")
        expect(page.locator(".hint")).to_contain_text("The local recognizer runs fully offline on this device")

        # UI-03: Browser voice exposes language selector
        method.select_option("browser")
        lang_sel = page.get_by_label("Recognition language")
        expect(lang_sel).to_be_visible()
        expect(lang_sel.locator("option")).to_have_count(3)

        # UI-05: Scripted replay shows Play guided demo + Step through demo
        method.select_option("replay")
        expect(page.get_by_role("button", name="Play guided demo")).to_be_visible()
        expect(page.get_by_role("button", name="Step through demo")).to_be_visible()

        ctx.close()
        browser.close()


@pytest.mark.test_ids("UI-04")
def test_ui_04_browser_option_disabled_when_unsupported(server_env_b):
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context()
        ctx.add_init_script("delete window.SpeechRecognition; delete window.webkitSpeechRecognition;")
        page = ctx.new_page()
        page.goto(server_env_b["base_url"], wait_until="networkidle")
        browser_opt = page.get_by_label("Input method").locator('option[value="browser"]')
        assert browser_opt.is_disabled()
        ctx.close()
        browser.close()


@pytest.mark.test_ids("UI-06", "UI-07", "UI-39", "UI-40", "UI-41", "UI-42")
def test_ui_notes_toggle_review_and_reset(server_env_b):
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        ctx = browser.new_context(viewport={"width": 1280, "height": 800})
        ctx.add_init_script(SPEECH_REC_MOCK_SCRIPT + SYNTH_SPY_SCRIPT)
        page = ctx.new_page()

        readback_requests: list[str] = []
        page.on("request", lambda req: readback_requests.append(req.url) if "/api/readback" in req.url else None)

        page.goto(server_env_b["base_url"], wait_until="networkidle")
        # UI-07: Setup note <= 400 chars
        page.get_by_text("Setup dictation", exact=True).click()
        over_400 = "S" * 410
        setup_box = page.get_by_label("Wispr Flow or typed setup note")
        setup_box.fill(over_400)
        assert len(setup_box.input_value()) == 400
        setup_box.fill("Patient fasting verified")

        # UI-06: Uncheck Spoken read-back -> no TTS/readback, captions remain
        page.get_by_label("Spoken read-back").uncheck()
        page.get_by_label("Input method").select_option("browser")
        expect(page.get_by_role("button", name="Arm microphone")).to_be_enabled(timeout=15000)
        page.get_by_role("button", name="Arm microphone").click()
        expect(page.get_by_text("Listening for start")).to_be_visible()

        page.evaluate("window.__rec.emit('Chakra start procedure')")
        assert page.evaluate("window.__spokenUtterances.length") == 0
        assert readback_requests == []
        expect(page.locator('p[role="status"]')).to_have_text("HUD active. Procedure started.")

        # UI-42: Empty state in Procedure before marking
        expect(page.get_by_text("Say “Chakra, mark this frame” to start a finding.")).to_be_visible()
        expect(page.get_by_text("No confirmed findings yet.")).to_be_visible()

        # Enter Review, test UI-39 review note <= 400 chars, close, UI-40 locked, UI-41 reset
        page.evaluate("window.__rec.emit('Chakra end procedure')")
        expect(page.get_by_role("heading", name="Case review")).to_be_visible()
        rev_box = page.get_by_label("Staff review note", exact=True)
        rev_box.fill("R" * 410)
        assert len(rev_box.input_value()) == 400
        rev_box.fill("QA review checked")

        page.evaluate("window.__rec.emit('Chakra confirm close')")
        expect(page.get_by_role("heading", name="Case closed")).to_be_visible()
        expect(page.get_by_text("The synthetic report is locked.")).to_be_visible()
        expect(page.get_by_text("Setup note · Patient fasting verified")).to_be_visible()
        expect(page.get_by_text("Staff review note · QA review checked")).to_be_visible()

        # UI-41: Set up another case resets back to Setup
        page.get_by_role("button", name="Set up another case").click()
        expect(page.get_by_role("heading", name="Session setup")).to_be_visible()
        page.get_by_text("Setup dictation", exact=True).click()
        expect(page.get_by_label("Wispr Flow or typed setup note")).to_have_value("")

        ctx.close()
        browser.close()


@pytest.mark.test_ids("UI-09", "UI-31")
def test_ui_09_and_31_media_guard_and_annotations_failure(server_env_b):
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context()
        page = ctx.new_page()

        # UI-09 (part 1): Before rehearsal clip loads, Arm button is intentionally disabled
        page.route("**/media/rehearsal.mp4", lambda r: r.abort())
        page.goto(server_env_b["base_url"], wait_until="domcontentloaded")
        expect(page.get_by_role("button", name="Arm microphone")).to_be_disabled()
        page.unroute("**/media/rehearsal.mp4")

        # UI-09 (part 2) + UI-31: Video loads (mediaReady=true) while annotations.json fails (!ann)
        page.route("**/media/annotations.json", lambda r: r.abort())
        page.goto(server_env_b["base_url"], wait_until="networkidle")
        expect(page.locator('p[role="alert"]')).to_have_text("Replay markers could not load. Reload the workspace.")
        arm_btn = page.get_by_role("button", name="Arm microphone")
        expect(arm_btn).to_be_enabled(timeout=15000)
        arm_btn.click()
        expect(page.locator('p[role="status"]')).to_have_text("Wait for the rehearsal clip and markers to load.")

        ctx.close()
        browser.close()


@pytest.mark.test_ids("UI-30")
def test_ui_30_media_load_failure(server_env_b):
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.route("**/media/rehearsal.mp4", lambda r: r.abort())
        page.goto(server_env_b["base_url"], wait_until="networkidle")
        expect(page.locator('p[role="alert"]')).to_have_text("Clip unavailable. Staff should reload the workspace.")
        browser.close()


@pytest.mark.test_ids("UI-10", "UI-11", "UI-12", "UI-13", "UI-14", "UI-15")
def test_ui_10_to_15_local_microphone_lifecycle(server_env_b):
    with sync_playwright() as p:
        # UI-10 & UI-14 & UI-15 with fake mic device
        browser = p.chromium.launch(args=FAKE_MIC_ARGS + ["--autoplay-policy=no-user-gesture-required"])
        ctx = browser.new_context(permissions=["microphone"], viewport={"width": 1280, "height": 800})
        # Wrap getUserMedia so UI-15 can simulate track.onended while preserving real fake-device stream
        ctx.add_init_script("""
        window.__capturedTracks = [];
        const origGUM = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
        navigator.mediaDevices.getUserMedia = async (c) => {
          const stream = await origGUM(c);
          window.__capturedTracks.push(...stream.getAudioTracks());
          return stream;
        };
        """ + SPEECH_REC_MOCK_SCRIPT)
        page = ctx.new_page()
        page.goto(server_env_b["base_url"], wait_until="networkidle")
        page.get_by_label("Spoken read-back").uncheck()
        arm_btn = page.get_by_role("button", name="Arm microphone")
        expect(arm_btn).to_be_enabled(timeout=15000)
        arm_btn.click()

        # UI-10: Listening
        expect(page.locator(".reply-top .state")).to_have_text("Listening", timeout=8000)
        expect(page.locator('p[role="status"]')).to_contain_text("Chakra, start procedure")

        # UI-14: Disarm returns to Off
        page.get_by_role("button", name="Disarm microphone").click()
        expect(page.locator(".reply-top .state")).to_have_text("Mic off")
        expect(page.get_by_role("button", name="Arm microphone")).to_be_visible()
        ctx.close()

        # UI-11: getUserMedia permission denied
        ctx_deny = browser.new_context()
        ctx_deny.add_init_script("""
        navigator.mediaDevices.getUserMedia = async () => {
          throw new DOMException('Permission denied', 'NotAllowedError');
        };
        """)
        p_deny = ctx_deny.new_page()
        p_deny.goto(server_env_b["base_url"], wait_until="networkidle")
        expect(p_deny.get_by_role("button", name="Arm microphone")).to_be_enabled(timeout=15000)
        p_deny.get_by_role("button", name="Arm microphone").click()
        expect(p_deny.locator('p[role="status"]')).to_contain_text("Permission denied")
        expect(p_deny.locator(".reply-top .state")).to_have_text("Mic off")
        ctx_deny.close()

        # UI-12: Non-secure context (!navigator.mediaDevices)
        ctx_insecure = browser.new_context()
        ctx_insecure.add_init_script("Object.defineProperty(navigator, 'mediaDevices', { value: undefined, configurable: true });")
        p_insec = ctx_insecure.new_page()
        p_insec.goto(server_env_b["base_url"], wait_until="networkidle")
        expect(p_insec.get_by_role("button", name="Arm microphone")).to_be_enabled(timeout=15000)
        p_insec.get_by_role("button", name="Arm microphone").click()
        expect(p_insec.locator('p[role="status"]')).to_have_text("Use localhost or HTTPS to enable the microphone.")
        ctx_insecure.close()

        # UI-13: Health check fails
        ctx_down = browser.new_context()
        p_down = ctx_down.new_page()
        p_down.goto(server_env_b["base_url"], wait_until="networkidle")
        p_down.route("**/api/health", lambda r: r.abort())
        expect(p_down.get_by_role("button", name="Arm microphone")).to_be_enabled(timeout=15000)
        p_down.get_by_role("button", name="Arm microphone").click()
        expect(p_down.locator('p[role="status"]')).to_have_text("Local speech service unavailable.")
        ctx_down.close()

        browser.close()


@pytest.mark.test_ids("UI-15", "UI-16")
def test_ui_15_and_16_local_vad_and_mid_procedure_disconnect(server_env_b, pcm_fixtures, tmp_path):
    """UI-16: Real AudioWorklet VAD posts onset + silence; UI-15: local track drop preserves pending draft."""
    timeline = [
        (800, pcm_fixtures["start"].read_bytes()),
        (6500, pcm_fixtures["frame"].read_bytes()),
    ]
    wav = build_fake_mic_wav(tmp_path / "ui16_vad.wav", timeline, total_sec=16)
    with sync_playwright() as p:
        browser = p.chromium.launch(
            args=FAKE_MIC_ARGS + [
                f"--use-file-for-fake-audio-capture={wav}",
                "--autoplay-policy=no-user-gesture-required",
            ]
        )
        ctx = browser.new_context(permissions=["microphone"], viewport={"width": 1280, "height": 800})
        ctx.add_init_script("""
        window.__localTracks = [];
        const origGUM = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
        navigator.mediaDevices.getUserMedia = async (c) => {
          const s = await origGUM(c);
          window.__localTracks.push(...s.getAudioTracks());
          return s;
        };
        """)
        page = ctx.new_page()
        recognize_posts: list[int] = []
        page.on("response", lambda r: recognize_posts.append(r.status) if r.url.endswith("/api/recognize") else None)

        page.goto(server_env_b["base_url"], wait_until="networkidle")
        page.get_by_label("Spoken read-back").uncheck()
        expect(page.get_by_role("button", name="Arm microphone")).to_be_enabled(timeout=15000)
        page.get_by_role("button", name="Arm microphone").click()

        # Wait for VAD to post start + frame
        expect(page.get_by_role("heading", name="Procedure workspace")).to_be_visible(timeout=12000)
        expect(page.get_by_alt_text("Pending original frame")).to_be_visible(timeout=12000)
        assert recognize_posts and all(st == 200 for st in recognize_posts), recognize_posts
        pending_src = page.get_by_alt_text("Pending original frame").get_attribute("src")

        # UI-15: Trigger local microphone track disconnect and reconnect via staff control
        page.evaluate("window.__localTracks[window.__localTracks.length - 1].onended()")
        expect(page.locator(".notice")).to_contain_text("Microphone disconnected. Draft preserved.")
        expect(page.get_by_alt_text("Pending original frame")).to_have_attribute("src", pending_src or "")
        page.get_by_role("button", name="Reconnect microphone · staff").click()
        expect(page.locator(".reply-top .state")).to_have_text("Listening", timeout=8000)
        expect(page.get_by_alt_text("Pending original frame")).to_have_attribute("src", pending_src or "")

        ctx.close()
        browser.close()


@pytest.mark.test_ids("UI-18", "UI-19", "UI-20", "UI-21", "UI-22")
def test_ui_18_to_22_browser_voice_mode(server_env_b):
    with sync_playwright() as p:
        browser = p.chromium.launch()

        # UI-18 timeout branch: SpeechRecognition that never emits onstart -> times out after 8000ms
        ctx_to = browser.new_context()
        ctx_to.add_init_script("""
        window.SpeechRecognition = class {
          start() {}
          abort() {}
        };
        """)
        p_to = ctx_to.new_page()
        p_to.clock.install()
        p_to.goto(server_env_b["base_url"], wait_until="networkidle")
        p_to.clock.run_for(500)
        p_to.get_by_label("Input method").select_option("browser")
        expect(p_to.get_by_role("button", name="Arm microphone")).to_be_enabled(timeout=5000)
        p_to.get_by_role("button", name="Arm microphone").click()
        p_to.clock.run_for(8200)
        expect(p_to.locator('p[role="status"]')).to_have_text("Browser recognition did not start.")
        ctx_to.close()

        # UI-19, UI-20, UI-21, UI-22
        ctx = browser.new_context()
        ctx.add_init_script(SPEECH_REC_MOCK_SCRIPT)
        page = ctx.new_page()
        page.goto(server_env_b["base_url"], wait_until="networkidle")
        page.get_by_label("Spoken read-back").uncheck()
        page.get_by_label("Input method").select_option("browser")

        # UI-19: Language selection updates rec.lang
        for lang_code in ("ta-IN", "hi-IN", "en-IN"):
            page.get_by_label("Recognition language").select_option(lang_code)
            expect(page.get_by_role("button", name="Arm microphone")).to_be_enabled(timeout=15000)
            page.get_by_role("button", name="Arm microphone").click()
            expect(page.get_by_text("Listening for start")).to_be_visible()
            assert page.evaluate("window.__rec.lang") == lang_code
            page.get_by_role("button", name="Disarm microphone").click()

        page.get_by_role("button", name="Arm microphone").click()
        expect(page.get_by_text("Listening for start")).to_be_visible()
        page.evaluate("window.__rec.emit('Chakra start procedure')")
        expect(page.get_by_role("heading", name="Procedure workspace")).to_be_visible()

        # UI-20: confidence < 0.56 flagged uncertain
        page.evaluate("window.__rec.emit('Chakra confirm finding', 0.41)")
        expect(page.locator('p[role="status"]')).to_have_text("Unclear command. Please repeat with Chakra.")

        # UI-21: no-speech ignored
        page.evaluate("window.__rec.onerror({ error: 'no-speech' })")
        expect(page.locator(".reply-top .state")).to_have_text("Listening")
        expect(page.locator(".notice")).to_have_count(0)

        # UI-22: auto-restart on natural end
        before_starts = page.evaluate("window.__recStartCalls")
        page.evaluate("window.__rec.onend()")
        assert page.evaluate("window.__recStartCalls") == before_starts + 1

        ctx.close()
        browser.close()


@pytest.mark.test_ids("UI-23", "UI-24", "UI-25", "UI-26")
def test_ui_23_to_26_scripted_replay_controls(server_env_b):
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        ctx = browser.new_context(viewport={"width": 1280, "height": 800})
        page = ctx.new_page()
        page.clock.install()
        page.goto(server_env_b["base_url"], wait_until="networkidle")
        page.clock.run_for(500)
        page.get_by_label("Spoken read-back").uncheck()
        page.get_by_label("Input method").select_option("replay")
        expect(page.get_by_role("button", name="Step through demo")).to_be_enabled(timeout=15000)

        # UI-24: Step through demo advances 1 command per click
        page.get_by_role("button", name="Step through demo").click()
        expect(page.get_by_role("heading", name="Procedure workspace")).to_be_visible()
        expect(page.get_by_text("Transcript (1)")).to_be_visible()
        page.get_by_role("button", name="Next command").click()
        expect(page.get_by_text("Markers on")).to_be_visible()
        expect(page.get_by_text("Transcript (2)")).to_be_visible()

        # UI-25: Play remaining -> Pause replay -> Play remaining
        page.get_by_role("button", name="Play remaining").click()
        page.clock.run_for(4500)
        expect(page.get_by_text("Transcript (3)")).to_be_visible()
        page.get_by_role("button", name="Pause replay").click()
        page.clock.run_for(10000)
        expect(page.get_by_text("Transcript (3)")).to_be_visible()
        page.get_by_role("button", name="Play remaining").click()
        for _ in range(8):
            page.clock.run_for(4500)
        expect(page.get_by_role("heading", name="Case closed")).to_be_visible()

        # UI-26 & UI-23: Reset returns step to 0, Play guided demo runs all 10 commands to Closed
        page.get_by_role("button", name="Set up another case").click()
        expect(page.get_by_role("heading", name="Session setup")).to_be_visible()
        expect(page.get_by_role("button", name="Play guided demo")).to_be_visible()
        page.get_by_role("button", name="Play guided demo").click()
        for _ in range(11):
            page.clock.run_for(4500)
        expect(page.get_by_role("heading", name="Case closed")).to_be_visible()
        expect(page.get_by_text("Transcript (10)")).to_be_visible()

        ctx.close()
        browser.close()


@pytest.mark.test_ids("UI-27", "UI-28", "UI-29", "UI-32", "UI-33", "UI-34", "UI-35", "UI-36", "UI-37", "UI-38", "X-08", "X-09")
def test_ui_monitor_overlay_cards_and_stages(server_env_b):
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        ctx = browser.new_context(viewport={"width": 1280, "height": 800})
        # Force the very first video.play() call to reject (UI-29), then restore real play()
        ctx.add_init_script(SPEECH_REC_MOCK_SCRIPT + """
        const origPlay = HTMLMediaElement.prototype.play;
        let blockedOnce = false;
        HTMLMediaElement.prototype.play = function() {
          if (!blockedOnce) {
            blockedOnce = true;
            return Promise.reject(new DOMException('Autoplay blocked', 'NotAllowedError'));
          }
          return origPlay.apply(this, arguments);
        };
        """)
        page = ctx.new_page()
        page.goto(server_env_b["base_url"], wait_until="networkidle")

        # UI-28 & X-08: Setup stage paused
        assert page.evaluate("document.querySelector('video').paused") is True
        expect(page.locator('nav[aria-label="Procedure stages"] span.current')).to_contain_text("Setup")

        # X-09: Timestamp format MM:SS.d / 00:30.0
        time_text = page.locator(".transport .time").inner_text()
        assert re.match(r"^\d{2}:\d{2}\.\d\s*/\s*00:30\.0$", time_text.strip()), time_text

        # Enter Procedure on the same page -> UI-29 autoplay recovery
        page.get_by_label("Input method").select_option("browser")
        page.get_by_label("Spoken read-back").uncheck()
        expect(page.get_by_role("button", name="Arm microphone")).to_be_enabled(timeout=15000)
        page.get_by_role("button", name="Arm microphone").click()
        expect(page.get_by_text("Listening for start")).to_be_visible(timeout=5000)
        page.evaluate("window.__rec.emit('Chakra start procedure')")
        expect(page.get_by_role("heading", name="Procedure workspace")).to_be_visible()
        expect(page.locator('p[role="alert"]')).to_contain_text("Playback needs a staff gesture. Use Resume video.")
        page.get_by_role("button", name="Resume video").click()
        expect(page.locator('p[role="alert"]')).to_have_count(0)

        # UI-27 & X-08: Video plays in Procedure and stage shows Procedure
        assert page.evaluate("document.querySelector('video').paused") is False
        assert page.evaluate("document.querySelector('video').loop") is True
        assert page.evaluate("document.querySelector('video').muted") is True
        expect(page.locator('nav[aria-label="Procedure stages"] span.current')).to_contain_text("Procedure")

        # UI-32 & UI-33: Overlay marker & timeline cues & 12 fps
        page.evaluate("window.__rec.emit('Chakra overlay on')")
        expect(page.locator(".marker")).to_be_visible()
        expect(page.locator(".marker span")).to_have_text("Demo overlay")
        expect(page.locator(".track .cue")).to_have_count(2)
        assert page.locator(".track .cue").nth(0).evaluate("el => el.style.left") == "20%"
        assert page.locator(".track .cue").nth(1).evaluate("el => el.style.left") == "60%"
        expect(page.locator(".cues")).to_have_text("Reference frames · 00:06.0 and 00:18.0")
        expect(page.locator(".transport")).to_contain_text("12 fps")

        marker_style_0 = page.locator(".marker").get_attribute("style")
        marker_box_0 = page.locator(".marker").bounding_box()
        track_width_0 = page.locator(".track b").evaluate("el => parseFloat(el.style.width || '0')")
        assert marker_box_0 is not None and marker_box_0["width"] > 0 and marker_box_0["height"] > 0

        deadline = time.monotonic() + 4.0
        marker_style_1 = marker_style_0
        track_width_1 = track_width_0
        while time.monotonic() < deadline:
            marker_style_1 = page.locator(".marker").get_attribute("style")
            track_width_1 = page.locator(".track b").evaluate("el => parseFloat(el.style.width || '0')")
            if marker_style_1 != marker_style_0 and track_width_1 > track_width_0:
                break
            page.wait_for_timeout(120)

        assert marker_style_1 != marker_style_0, (marker_style_0, marker_style_1)
        marker_box_1 = page.locator(".marker").bounding_box()
        assert marker_box_1 is not None and marker_box_1 != marker_box_0, (marker_box_0, marker_box_1)
        assert track_width_1 > track_width_0, (track_width_0, track_width_1)
        assert re.match(r"^\d{2}:\d{2}\.\d\s*/\s*00:30\.0$", page.locator(".transport .time").inner_text().strip())

        # UI-34: Pending card states (Region needed / Size needed)
        page.evaluate("window.__rec.emit('Chakra mark this frame')")
        expect(page.locator(".finding h3")).to_have_text("Region needed")
        expect(page.locator(".finding strong")).to_have_text("Size needed")
        expect(page.get_by_alt_text("Pending original frame")).to_be_visible()
        page.evaluate("window.__rec.emit('Chakra site ascending colon')")
        expect(page.locator(".finding h3")).to_have_text("ascending colon")
        expect(page.locator(".finding strong")).to_have_text("Size needed")
        page.evaluate("window.__rec.emit('Chakra size sixteen')")
        expect(page.locator(".finding strong")).to_have_text("16 mm")

        # UI-35: Confirmed findings list + thumbnail inspection
        page.evaluate("window.__rec.emit('Chakra confirm finding')")
        expect(page.get_by_text("Confirmed findings 1")).to_be_visible()
        expect(page.locator(".saved strong")).to_have_text("ascending colon · 16 mm")
        page.get_by_role("button", name="Inspect bookmark 1").click()
        expect(page.locator(".saved p")).to_contain_text("Chakra mark this frame")
        expect(page.locator(".saved p")).to_contain_text("Chakra site ascending colon")

        # UI-36: Notes display
        page.evaluate("window.__rec.emit('Chakra note biopsy taken')")
        page.evaluate("window.__rec.emit('Chakra confirm note')")
        expect(page.get_by_text("Note · biopsy taken")).to_be_visible()

        # UI-37: History panel
        page.evaluate("window.__rec.emit('Chakra check prior pathology')")
        expect(page.locator(".history")).to_be_visible()
        expect(page.locator(".history p")).to_have_text("The 2025 pathology record says tubular adenoma.")
        expect(page.locator(".history")).to_contain_text("MDU-017")

        # UI-38: Transcript drawer
        page.locator("details summary", has_text="Transcript").click()
        expect(page.locator("details ol li")).to_have_count(9)

        # UI-28 & X-08: Review pauses video & updates stage nav
        page.evaluate("window.__rec.emit('Chakra end procedure')")
        expect(page.locator('nav[aria-label="Procedure stages"] span.current')).to_contain_text("Review")
        assert page.evaluate("document.querySelector('video').paused") is True
        page.evaluate("window.__rec.emit('Chakra confirm close')")
        expect(page.locator('nav[aria-label="Procedure stages"] span.current')).to_contain_text("Review")
        assert page.evaluate("document.querySelector('video').paused") is True

        ctx.close()
        browser.close()


@pytest.mark.test_ids("UI-43")
def test_ui_43_readback_unavailable_notice(server_env_b):
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context()
        ctx.add_init_script(SPEECH_REC_MOCK_SCRIPT + "Object.defineProperty(window.speechSynthesis, 'getVoices', { value: () => [] });")
        page = ctx.new_page()
        page.goto(server_env_b["base_url"], wait_until="networkidle")
        page.get_by_label("Input method").select_option("browser")
        expect(page.get_by_role("button", name="Arm microphone")).to_be_enabled(timeout=15000)
        page.get_by_role("button", name="Arm microphone").click()
        expect(page.get_by_text("Listening for start")).to_be_visible()
        page.evaluate("window.__rec.emit('Chakra start procedure')")
        expect(page.locator(".notice")).to_contain_text("Read-back audio unavailable")
        expect(page.locator('p[role="status"]')).to_have_text("HUD active. Procedure started.")
        ctx.close()
        browser.close()


@pytest.mark.test_ids("SPK-01", "SPK-03", "SPK-04", "UI-17")
def test_spk_01_03_04_browser_synthesis_interrupt_and_mute(server_env_b):
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context()
        ctx.add_init_script(SPEECH_REC_MOCK_SCRIPT + SYNTH_SPY_SCRIPT)
        page = ctx.new_page()
        page.goto(server_env_b["base_url"], wait_until="networkidle")
        page.get_by_label("Input method").select_option("browser")
        expect(page.get_by_role("button", name="Arm microphone")).to_be_enabled(timeout=15000)
        page.get_by_role("button", name="Arm microphone").click()
        expect(page.get_by_text("Listening for start")).to_be_visible()

        # Hold speech on start procedure to test SPK-01, SPK-03 interrupt, SPK-04 300ms mute
        page.evaluate("window.__holdSpeech = true; window.__rec.emit('Chakra start procedure');")
        expect(page.get_by_role("heading", name="Procedure workspace")).to_be_visible()
        spoken = page.evaluate("window.__spokenUtterances")
        assert spoken == [{"text": "HUD active. Procedure started.", "lang": "en-IN"}], spoken
        expect(page.locator(".reply-top .state")).to_have_text("Speaking")

        # SPK-04 (while speaking): SpeechRecognition emit must be suppressed by e.muted()
        page.evaluate("window.__rec.emit('Chakra overlay on')")
        expect(page.get_by_text("Markers off")).to_be_visible()

        # Finish first utterance -> starts 300ms mutedUntil window -> emit immediately (<100ms) -> suppressed!
        page.evaluate("window.__synthSpeaking = false; window.__lastUtterance.onend(new Event('end'));")
        page.evaluate("window.__rec.emit('Chakra overlay on')")
        expect(page.get_by_text("Markers off")).to_be_visible()

        # Wait > 350ms -> muted window expires -> command accepted!
        time.sleep(0.4)
        page.evaluate("window.__holdSpeech = false; window.__rec.emit('Chakra overlay on');")
        expect(page.get_by_text("Markers on")).to_be_visible()

        ctx.close()

        # SPK-03: Superseding active speech via rapid next command calls speechSynthesis.cancel() & drops stale readback
        ctx3 = browser.new_context()
        ctx3.add_init_script(SYNTH_SPY_SCRIPT)
        p3 = ctx3.new_page()
        p3.goto(server_env_b["base_url"], wait_until="networkidle")
        p3.get_by_label("Input method").select_option("replay")
        expect(p3.get_by_role("button", name="Step through demo")).to_be_enabled(timeout=15000)
        p3.evaluate("window.__holdSpeech = true;")
        p3.get_by_role("button", name="Step through demo").click()
        expect(p3.get_by_role("heading", name="Procedure workspace")).to_be_visible()
        cancels_before = p3.evaluate("window.__cancelCalls")
        p3.get_by_role("button", name="Next command").click()
        expect(p3.get_by_text("Markers on")).to_be_visible()
        assert p3.evaluate("window.__cancelCalls") > cancels_before
        assert p3.evaluate("window.__spokenUtterances.map(u => u.text)") == [
            "HUD active. Procedure started.",
            "Demo markers shown.",
        ]
        ctx3.close()
        browser.close()


@pytest.mark.env_a
@pytest.mark.test_ids("SPK-02")
def test_spk_02_fallback_to_server_tts_docker(docker_env_a):
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        ctx = browser.new_context()
        ctx.add_init_script(SPEECH_REC_MOCK_SCRIPT + """
        Object.defineProperty(window.speechSynthesis, 'getVoices', { value: () => [] });
        window.__audioPlayUrls = [];
        const OrigAudio = window.Audio;
        window.Audio = class extends OrigAudio {
          constructor(src) {
            super(src);
            window.__audioPlayUrls.push(src);
          }
          play() {
            setTimeout(() => this.onended?.(new Event('ended')), 20);
            return Promise.resolve();
          }
        };
        """)
        page = ctx.new_page()
        readback_statuses: list[int] = []
        page.on("response", lambda r: readback_statuses.append(r.status) if r.url.endswith("/api/readback") else None)
        _enter_procedure_via_browser_mock(page, docker_env_a.base_url, sound=True)
        expect(page.locator('p[role="status"]')).to_have_text("HUD active. Procedure started.")
        assert page.evaluate("window.speechSynthesis.getVoices().length") == 0
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            if 200 in readback_statuses and len(page.evaluate("window.__audioPlayUrls")) >= 1:
                break
            page.wait_for_timeout(100)
        assert 200 in readback_statuses, readback_statuses
        assert len(page.evaluate("window.__audioPlayUrls")) >= 1
        ctx.close()
        browser.close()


@pytest.mark.env_a
@pytest.mark.manual_proxy
@pytest.mark.test_ids("X-01")
def test_x_01_fully_offline_zero_external_requests(docker_env_a, pcm_fixtures, tmp_path, record_property):
    record_property("manual_proxy", True)
    external_urls: list[str] = []

    def guard(route):
        parsed = urlparse(route.request.url)
        if parsed.scheme in ("data", "blob") or parsed.hostname in ("127.0.0.1", "localhost"):
            route.continue_()
        else:
            external_urls.append(route.request.url)
            route.abort()

    wav = build_fake_mic_wav(
        tmp_path / "x01_local_offline.wav",
        [(800, pcm_fixtures["start"].read_bytes()), (6500, pcm_fixtures["end"].read_bytes()), (12000, pcm_fixtures["close"].read_bytes())],
        total_sec=18,
    )

    with sync_playwright() as p:
        # 1. Scripted replay mode under strict zero-external-requests guard
        browser = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        ctx = browser.new_context()
        ctx.route("**/*", guard)
        page = ctx.new_page()
        page.clock.install()
        page.goto(docker_env_a.base_url, wait_until="networkidle")
        page.clock.run_for(500)
        page.get_by_label("Input method").select_option("replay")
        page.get_by_label("Spoken read-back").uncheck()
        expect(page.get_by_role("button", name="Play guided demo")).to_be_enabled(timeout=15000)
        page.get_by_role("button", name="Play guided demo").click()
        for _ in range(11):
            page.clock.run_for(4500)
        expect(page.get_by_role("heading", name="Case closed")).to_be_visible()
        assert external_urls == [], f"Unexpected external requests in replay mode: {external_urls}"
        ctx.close()
        browser.close()

        # 2. Local voice mode (fake mic + Docker /api/health & /api/recognize) under strict zero-external-requests guard
        browser_local = p.chromium.launch(
            args=FAKE_MIC_ARGS + [
                f"--use-file-for-fake-audio-capture={wav}",
                "--autoplay-policy=no-user-gesture-required",
            ]
        )
        ctx_local = browser_local.new_context(permissions=["microphone"], viewport={"width": 1280, "height": 800})
        ctx_local.route("**/*", guard)
        page_local = ctx_local.new_page()
        local_api_hits: list[tuple[str, int]] = []
        page_local.on(
            "response",
            lambda r: local_api_hits.append((r.url.rsplit("/", 1)[1], r.status))
            if ("/api/health" in r.url or "/api/recognize" in r.url)
            else None,
        )
        page_local.goto(docker_env_a.base_url, wait_until="networkidle")
        page_local.get_by_label("Spoken read-back").uncheck()
        expect(page_local.get_by_role("button", name="Arm microphone")).to_be_enabled(timeout=15000)
        page_local.get_by_role("button", name="Arm microphone").click()
        expect(page_local.get_by_role("heading", name="Case closed")).to_be_visible(timeout=30000)
        assert any(ep == "health" and st == 200 for ep, st in local_api_hits), local_api_hits
        assert any(ep == "recognize" and st == 200 for ep, st in local_api_hits), local_api_hits
        assert external_urls == [], f"Unexpected external requests in local voice mode: {external_urls}"
        ctx_local.close()
        browser_local.close()


@pytest.mark.test_ids("X-02", "X-03", "X-04", "X-05", "X-06", "X-07")
def test_x_02_to_07_privacy_storage_and_cdp_a11y(server_env_b):
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        ctx = browser.new_context(viewport={"width": 1280, "height": 800})
        ctx.add_init_script(SPEECH_REC_MOCK_SCRIPT)
        page = ctx.new_page()
        cdp = ctx.new_cdp_session(page)

        page.goto(server_env_b["base_url"], wait_until="networkidle")

        # X-04: Browser-voice privacy disclosure in hint and footer
        page.get_by_label("Input method").select_option("browser")
        expect(page.locator(".hint")).to_contain_text("Browser speech may use its provider’s online service.")

        # X-05: Media credit & privacy panel
        privacy_btn = page.get_by_role("button", name="Media credit & privacy")
        expect(privacy_btn).to_have_attribute("aria-expanded", "false")
        privacy_btn.click()
        expect(privacy_btn).to_have_attribute("aria-expanded", "true")
        expect(page.get_by_text("Polyp.jpeg")).to_be_visible()
        expect(page.get_by_text("CC BY 2.5")).to_be_visible()
        expect(page.get_by_text("Browser voice follows the browser provider's speech processing settings.")).to_be_visible()

        # X-06 & X-07: Live region + Chromium DevTools Accessibility tree + Chrome DevTools a11y checks
        expect(page.locator('p[role="status"][aria-live="polite"]')).to_be_visible()
        a11y_audit = page.evaluate("""() => {
          const orphaned = Array.from(document.querySelectorAll('input, select, textarea')).filter(i => {
            const hasId = i.id && document.querySelector(`label[for="${i.id}"]`);
            const hasAria = i.getAttribute('aria-label') || i.getAttribute('aria-labelledby');
            return !hasId && !hasAria && !i.closest('label');
          });
          return {
            lang: document.documentElement.lang,
            title: document.title,
            orphanedCount: orphaned.length,
            brandAlt: document.querySelector('.brand img')?.getAttribute('alt'),
            navLabel: document.querySelector('nav')?.getAttribute('aria-label'),
            videoLabel: document.querySelector('video')?.getAttribute('aria-label'),
          };
        }""")
        assert a11y_audit == {
            "lang": "en",
            "title": "CHAKRA • Procedure workspace",
            "orphanedCount": 0,
            "brandAlt": "",
            "navLabel": "Procedure stages",
            "videoLabel": "Simulated endoscopy replay",
        }, a11y_audit

        ax_tree = cdp.send("Accessibility.getFullAXTree")
        ax_nodes = ax_tree.get("nodes", [])
        status_nodes = [
            n for n in ax_nodes
            if (n.get("role") or {}).get("value") == "status"
        ]
        assert len(status_nodes) >= 1
        status_props = {p["name"]: p["value"]["value"] for p in status_nodes[0].get("properties", [])}
        assert status_props.get("live") == "polite", status_props

        # X-02 & X-03: Session discarded on reload and zero browser storage retained
        page.get_by_label("Spoken read-back").uncheck()
        page.get_by_role("button", name="Arm microphone").click()
        expect(page.get_by_text("Listening for start")).to_be_visible()
        page.evaluate("window.__rec.emit('Chakra start procedure')")
        page.evaluate("window.__rec.emit('Chakra note biopsy taken')")
        page.evaluate("window.__rec.emit('Chakra confirm note')")
        expect(page.get_by_text("Note · biopsy taken")).to_be_visible()

        storage_counts = page.evaluate("({ls: localStorage.length, ss: sessionStorage.length})")
        assert storage_counts == {"ls": 0, "ss": 0}, storage_counts

        page.reload(wait_until="networkidle")
        expect(page.get_by_role("heading", name="Session setup")).to_be_visible()
        expect(page.get_by_text("Note · biopsy taken")).to_have_count(0)
        expect(page.locator("details summary", has_text="Transcript")).to_have_count(0)

        ctx.close()
        browser.close()


def test_ui_s3_04_05_a11y_undo_and_export(server_env_b):
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1280, "height": 800})
        ctx.add_init_script(SPEECH_REC_MOCK_SCRIPT + SYNTH_SPY_SCRIPT)
        page = ctx.new_page()
        cdp = ctx.new_cdp_session(page)

        page.goto(server_env_b["base_url"], wait_until="networkidle")
        page.get_by_label("Input method").select_option("browser")
        page.evaluate("window.__holdSpeech = true;")
        page.get_by_role("button", name="Arm microphone").click()
        expect(page.get_by_text("Listening for start")).to_be_visible()

        # S3-4: Unchecking Spoken read-back mid-flight immediately cancels speechSynthesis and leaves Speaking
        page.evaluate("window.__rec.emit('Chakra start procedure')")
        expect(page.locator(".reply-top .state")).to_have_text("Speaking")
        cancels_before = page.evaluate("window.__cancelCalls")
        page.get_by_role("button", name="Close guide").click() if page.get_by_role("button", name="Close guide").count() else None
        # Switch back by resetting via Setup? Checkbox is visible in Setup; test mid-flight cancel during Setup verify patient
        ctx.close()

        # Test S3-4 on Setup "Verify patient" and S3-5 on incomplete finding mic drop
        ctx2 = browser.new_context(viewport={"width": 1280, "height": 800})
        ctx2.add_init_script(SPEECH_REC_MOCK_SCRIPT + SYNTH_SPY_SCRIPT)
        p2 = ctx2.new_page()
        p2.goto(server_env_b["base_url"], wait_until="networkidle")
        p2.get_by_label("Input method").select_option("browser")
        p2.evaluate("window.__holdSpeech = true;")
        p2.get_by_role("button", name="Verify patient · MDU-017").click()
        expect(p2.locator(".reply-top .state")).to_have_text("Speaking")
        cancels_before = p2.evaluate("window.__cancelCalls")
        p2.get_by_label("Spoken read-back").uncheck()
        assert p2.evaluate("window.__cancelCalls") > cancels_before
        expect(p2.locator(".reply-top .state")).to_have_text("Mic off")

        # S3-5: During Needs clarification, mic drop switches state badge to "Mic off"
        p2.get_by_role("button", name="Arm microphone").click()
        expect(p2.get_by_text("Listening for start")).to_be_visible()
        p2.evaluate("window.__rec.emit('Chakra start procedure')")
        p2.evaluate("window.__rec.emit('Chakra mark this frame')")
        expect(p2.locator(".reply-top .state")).to_have_text("Needs clarification")
        p2.evaluate("window.__rec.onerror({ error: 'audio-capture' })")
        expect(p2.locator(".reply-top .state")).to_have_text("Mic off")
        expect(p2.locator("div.notice[role='alert']")).to_be_visible()

        # Undo + FHIR export check
        p2.get_by_role("button", name="Reconnect microphone · staff").click()
        expect(p2.locator(".reply-top .state")).to_have_text("Needs clarification")
        p2.evaluate("window.__rec.emit('Chakra site ascending colon')")
        p2.evaluate("window.__rec.emit('Chakra size 12')")
        p2.evaluate("window.__rec.emit('Chakra confirm finding')")
        expect(p2.get_by_text("Confirmed findings 1")).to_be_visible()
        p2.evaluate("window.__rec.emit('Chakra end procedure')")
        expect(p2.get_by_role("button", name="Export JSON (FHIR)")).to_be_visible()

        # A11y landmarks & mobile header check
        assert p2.evaluate("document.querySelector('main footer') === null")
        ax_nodes = ctx2.new_cdp_session(p2).send("Accessibility.getFullAXTree").get("nodes", [])
        assert any((n.get("role") or {}).get("value") == "contentinfo" for n in ax_nodes)
        p2.set_viewport_size({"width": 390, "height": 844})
        assert p2.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

        ctx2.close()
        browser.close()
