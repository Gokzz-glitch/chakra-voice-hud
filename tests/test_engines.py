"""Automated Recognition Engine tests (ENG-01..08) for Vosk & PocketSphinx."""
from __future__ import annotations

import json
import sys
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest
import vosk

from conftest import (
    EXPECTED_FIXTURE_TEXT,
    SERVER_DIR,
    make_noise,
    make_silence,
    mix_noise,
    prepend_silence,
    synthesize_sapi_pcm,
)

if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

import commands  # noqa: E402


COMMAND_KEYS = ("start", "frame", "correct", "confirm", "history", "end", "close")


@pytest.mark.test_ids("ENG-01")
@pytest.mark.manual_proxy
def test_eng_01_vosk_free_form(pcm_fixtures, tmp_path, record_property):
    """ENG-01: Vosk recognizes 'Chakra ...' commands, paused notes, and OOV HUD tokens."""
    record_property("manual_proxy", True)
    for key in COMMAND_KEYS:
        pcm = pcm_fixtures[key].read_bytes()
        res = commands.recognize_vosk(pcm)
        assert res["text"] == EXPECTED_FIXTURE_TEXT[key], (key, res)
        assert res["uncertain"] is False, (key, res)

    # Free-form note outside structured payload grammar
    note_pcm = synthesize_sapi_pcm("Chakra note biopsy taken from polyp", tmp_path, stem="eng01_note")
    note_res = commands.recognize_vosk(note_pcm)
    assert note_res["text"].startswith("chakra note "), note_res
    assert "biopsy" in note_res["text"], note_res
    assert note_res["uncertain"] is False, note_res

    # Paused/comma note ("Chakra, note, biopsy taken" and explicit 400ms gap) + confirm note
    comma_note_pcm = synthesize_sapi_pcm("Chakra, note, biopsy taken", tmp_path, stem="eng01_comma_note")
    assert commands.recognize_vosk(comma_note_pcm) == {"text": "chakra note biopsy taken", "uncertain": False}

    wake_only = synthesize_sapi_pcm("Chakra", tmp_path, stem="eng01_wake_only")
    note_only = synthesize_sapi_pcm("note biopsy taken", tmp_path, stem="eng01_note_only")
    gap_note_pcm = wake_only + make_silence(400) + note_only
    assert commands.recognize_vosk(gap_note_pcm) == {"text": "chakra note biopsy taken", "uncertain": False}

    confirm_note_pcm = synthesize_sapi_pcm("Chakra confirm note", tmp_path, stem="eng01_confirm_note")
    assert commands.recognize_vosk(confirm_note_pcm) == {"text": "chakra confirm note", "uncertain": False}

    # Vosk-OOV HUD domain commands must not produce confident hallucinations
    oov_checks = [
        ("eng01_cecum", "Chakra mark this frame cecum five millimeters", ("cecum",)),
        ("eng01_sigmoid", "Chakra mark this frame sigmoid colon eight millimeters", ("sigmoid colon",)),
        ("eng01_bookmark", "Chakra bookmark frame rectum four millimeters", ("bookmark frame",)),
        ("eng01_pichla", "Chakra pichla report dikhao", ("chakra pichla report dikhao",)),
        ("eng01_aaru", "Chakra mark this frame ascending colon aaru millimeters", ("aaru",)),
        ("eng01_chhe_mm", "Chakra mark this frame ascending colon chhe millimeters", ("chhe",)),
        ("eng01_chhe_nomm", "Chakra mark this frame ascending colon chhe", ("chhe",)),
        ("eng01_aaru_nomm", "Chakra mark this frame ascending colon aaru", ("aaru", "chhe")),
    ]
    for stem, phrase, expected_subs in oov_checks:
        pcm = synthesize_sapi_pcm(phrase, tmp_path, stem=stem)
        res = commands.recognize_vosk(pcm)
        assert any(sub in res["text"] for sub in expected_subs), (phrase, res)
        assert res["uncertain"] is False, (phrase, res)

    # Legitimate missing-size mark command must remain confident and not hallucinate a size
    colon_nosize_pcm = synthesize_sapi_pcm("Chakra mark this frame ascending colon", tmp_path, stem="eng01_colon_nosize")
    assert commands.recognize_vosk(colon_nosize_pcm) == {
        "text": "chakra mark this frame ascending colon",
        "uncertain": False,
    }

    # Free-form out-of-grammar stays on Vosk path (does not trigger OOV PocketSphinx fallback)
    hello_pcm = synthesize_sapi_pcm("Chakra hello world", tmp_path, stem="eng01_hello")
    hello_res = commands.recognize_vosk(hello_pcm)
    assert "overlay" not in hello_res["text"], hello_res

    weather_pcm = synthesize_sapi_pcm("Chakra what is the weather today", tmp_path, stem="eng01_weather")
    weather_res = commands.recognize_vosk(weather_pcm)
    assert "mark this frame" not in weather_res["text"] and "chhe" not in weather_res["text"], weather_res
    assert weather_res["uncertain"] is True, weather_res

    how_pcm = synthesize_sapi_pcm("Chakra how are you doing", tmp_path, stem="eng01_how")
    how_res = commands.recognize_vosk(how_pcm)
    assert "show history" not in how_res["text"], how_res
    assert how_res["uncertain"] is True, how_res


@pytest.mark.test_ids("ENG-02")
def test_eng_02_pocketsphinx_bounded(pcm_fixtures):
    """ENG-02: PocketSphinx bounded JSGF grammar recognizes all HUD command fixtures."""
    eng = commands.decoder()
    for key in COMMAND_KEYS:
        pcm = pcm_fixtures[key].read_bytes()
        res = commands.recognize(eng, pcm)
        assert res["text"] == EXPECTED_FIXTURE_TEXT[key], (key, res)
        assert res["uncertain"] is False, (key, res)


@pytest.mark.test_ids("ENG-03")
def test_eng_03_vosk_wake_word_gate(pcm_fixtures, tmp_path):
    """ENG-03: Vosk rejects speech without leading 'chakra' wake word."""
    for key in ("unaddressed", "room"):
        res = commands.recognize_vosk(pcm_fixtures[key].read_bytes())
        assert res == {"text": "", "uncertain": True}, (key, res)

    shaq_pcm = synthesize_sapi_pcm("Shaq start procedure", tmp_path, stem="eng03_shaq")
    assert commands.recognize_vosk(shaq_pcm) == {"text": "", "uncertain": True}

    delayed_pcm = prepend_silence(pcm_fixtures["start"].read_bytes(), 800)
    assert commands.recognize_vosk(delayed_pcm) == {"text": "", "uncertain": True}

    # Brief leading silence (< 500ms) must still pass
    brief_sil_pcm = prepend_silence(pcm_fixtures["start"].read_bytes(), 300)
    assert commands.recognize_vosk(brief_sil_pcm) == {"text": "chakra start procedure", "uncertain": False}

    # Leading speech before 'chakra' (even when wake start_frame <= 50) must be rejected
    for stem, phrase in (
        ("eng03_not_chakra", "Not chakra confirm close"),
        ("eng03_please_chakra", "Please Chakra confirm finding"),
        ("eng03_um_chakra", "um Chakra start procedure"),
        ("eng03_hey_chakra", "Hey Chakra start procedure"),
    ):
        pcm = synthesize_sapi_pcm(phrase, tmp_path, stem=stem)
        res = commands.recognize_vosk(pcm)
        assert res == {"text": "", "uncertain": True}, (phrase, res)


@pytest.mark.test_ids("ENG-04")
def test_eng_04_pocketsphinx_wake_word_gate(pcm_fixtures):
    """ENG-04: PocketSphinx rejects missing wake word or wake word starting after frame 50."""
    eng = commands.decoder()
    for key in ("unaddressed", "room"):
        res = commands.recognize(eng, pcm_fixtures[key].read_bytes())
        assert res == {"text": "", "uncertain": True}, (key, res)

    delayed_pcm = prepend_silence(pcm_fixtures["start"].read_bytes(), 800)
    res_delayed = commands.recognize(eng, delayed_pcm)
    assert res_delayed == {"text": "", "uncertain": True}, res_delayed


@pytest.mark.test_ids("ENG-05")
def test_eng_05_empty_and_noise_no_hypothesis(pcm_fixtures):
    """ENG-05: Empty/short PCM, pure silence, and white noise return empty uncertain without poisoning engine."""
    eng = commands.decoder()
    samples = [
        ("empty_0b", b""),
        ("short_100b", b"\x00" * 100),
        ("silence_100ms", make_silence(100)),
        ("silence_1000ms", make_silence(1000)),
        ("noise_1000ms", make_noise(1000, amplitude=2500, seed=42)),
    ]
    for label, pcm in samples:
        res_v = commands.recognize_vosk(pcm)
        res_p = commands.recognize(eng, pcm)
        assert res_v == {"text": "", "uncertain": True}, (label, res_v)
        assert res_p == {"text": "", "uncertain": True}, (label, res_p)

    # Engine must remain reusable after 0-byte/short PCM (no 'Utterance already started' state leak)
    res_reuse = commands.recognize(eng, pcm_fixtures["start"].read_bytes())
    assert res_reuse == {"text": "chakra start procedure", "uncertain": False}, res_reuse


@pytest.mark.test_ids("ENG-06")
def test_eng_06_vosk_uncertain_threshold(pcm_fixtures, monkeypatch):
    """ENG-06: Vosk sets uncertain=True for conf<0.5 or [unk], False for conf>=0.5, and handles noisy speech."""
    start_pcm = pcm_fixtures["start"].read_bytes()

    def make_fake_kaldi(payload_result: list[dict]):
        class FakeKaldiRecognizer:
            def __init__(self, model, sample_rate, grammar=None):
                self.model = model
                self.sample_rate = sample_rate
                self.grammar = grammar

            def SetWords(self, flag: bool):
                pass

            def AcceptWaveform(self, data: bytes) -> bool:
                return True

            def FinalResult(self) -> str:
                return json.dumps({
                    "text": " ".join(w["word"] for w in payload_result),
                    "result": payload_result,
                })

        return FakeKaldiRecognizer

    # conf = 0.49 -> uncertain=True
    monkeypatch.setattr(
        vosk,
        "KaldiRecognizer",
        make_fake_kaldi([{"word": "start", "conf": 0.49}, {"word": "procedure", "conf": 0.95}]),
    )
    res_low = commands.recognize_vosk(start_pcm)
    assert res_low["text"] == "chakra start procedure"
    assert res_low["uncertain"] is True

    # conf = 0.50 -> uncertain=False
    monkeypatch.setattr(
        vosk,
        "KaldiRecognizer",
        make_fake_kaldi([{"word": "start", "conf": 0.50}, {"word": "procedure", "conf": 0.95}]),
    )
    res_ok = commands.recognize_vosk(start_pcm)
    assert res_ok["text"] == "chakra start procedure"
    assert res_ok["uncertain"] is False

    # [unk] token in payload -> uncertain=True
    monkeypatch.setattr(
        vosk,
        "KaldiRecognizer",
        make_fake_kaldi([{"word": "start", "conf": 0.95}, {"word": "[unk]", "conf": 0.99}]),
    )
    res_unk = commands.recognize_vosk(start_pcm)
    assert res_unk["uncertain"] is True

    # Real noisy speech check without monkeypatch
    monkeypatch.undo()
    noisy_pcm = mix_noise(start_pcm, scale=0.4, amplitude=1500, seed=7)
    res_noisy = commands.recognize_vosk(noisy_pcm)
    assert res_noisy["uncertain"] is True, res_noisy


@pytest.mark.test_ids("ENG-07")
def test_eng_07_pocketsphinx_uncertain_threshold():
    """ENG-07: PocketSphinx sets uncertain=True if segment prob<0.4 and rejects start_frame>50."""

    class StubEngine:
        def __init__(self, segments):
            self._segments = segments

        def start_utt(self):
            pass

        def process_raw(self, audio, no_search, full_utt):
            pass

        def end_utt(self):
            pass

        def hyp(self):
            return SimpleNamespace(hypstr=" ".join(s.word for s in self._segments))

        def seg(self):
            return self._segments

    def segs(prob: float, start_frame: int):
        return [
            SimpleNamespace(word="chakra(2)", prob=0.99, start_frame=start_frame),
            SimpleNamespace(word="start", prob=prob, start_frame=start_frame + 20),
            SimpleNamespace(word="procedure", prob=0.95, start_frame=start_frame + 40),
        ]

    res_low = commands.recognize(StubEngine(segs(0.39, 0)), b"\x00" * 3200)
    assert res_low == {"text": "chakra start procedure", "uncertain": True}

    res_ok = commands.recognize(StubEngine(segs(0.40, 0)), b"\x00" * 3200)
    assert res_ok == {"text": "chakra start procedure", "uncertain": False}

    res_frame_50 = commands.recognize(StubEngine(segs(0.95, 50)), b"\x00" * 3200)
    assert res_frame_50 == {"text": "chakra start procedure", "uncertain": False}

    res_frame_51 = commands.recognize(StubEngine(segs(0.95, 51)), b"\x00" * 3200)
    assert res_frame_51 == {"text": "", "uncertain": True}


@pytest.mark.test_ids("ENG-08")
def test_eng_08_pcm_format_compatibility(pcm_fixtures):
    """ENG-08: Both engines accept 16 kHz mono int16 LE PCM as bytes and bytearray."""
    eng = commands.decoder()
    for key in COMMAND_KEYS:
        pcm_path: Path = pcm_fixtures[key]
        wav_path: Path = pcm_fixtures[f"{key}_wav"]
        with wave.open(str(wav_path), "rb") as wf:
            assert wf.getnchannels() == 1
            assert wf.getsampwidth() == 2
            wav_dur = wf.getnframes() / wf.getframerate()
        pcm_bytes = pcm_path.read_bytes()
        assert len(pcm_bytes) >= 3200 and len(pcm_bytes) % 2 == 0
        pcm_dur = len(pcm_bytes) / 32000.0  # 16 kHz * 1 ch * 2 bytes/sample
        assert abs(pcm_dur - wav_dur) < 0.1, (key, pcm_dur, wav_dur)

        res_v_bytes = commands.recognize_vosk(pcm_bytes)
        res_v_ba = commands.recognize_vosk(bytearray(pcm_bytes))
        res_p_bytes = commands.recognize(eng, pcm_bytes)
        res_p_ba = commands.recognize(eng, bytearray(pcm_bytes))

        assert res_v_bytes == res_v_ba
        assert res_p_bytes == res_p_ba
        assert res_v_bytes["text"].startswith("chakra ")
        assert res_p_bytes["text"].startswith("chakra ")


def test_eng_decoder_cache_and_concurrency(pcm_fixtures):
    """Cached PocketSphinx JSGF/KWS decoders reuse instances per thread and are thread-safe under concurrency."""
    import threading

    d1 = commands.decoder()
    d2 = commands.decoder()
    assert d1 is d2
    assert commands.vosk_model() is commands.vosk_model()

    start_pcm = pcm_fixtures["start"].read_bytes()
    results = []
    errors = []
    barrier = threading.Barrier(4)

    def worker(idx: int):
        try:
            barrier.wait(timeout=10)
            res = commands.recognize_vosk(start_pcm) if idx % 2 == 0 else commands.recognize(commands.decoder(), start_pcm)
            results.append(res)
        except Exception as exc:
            errors.append(repr(exc))

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)
    assert errors == []
    assert len(results) == 4
    assert all(r == {"text": "chakra start procedure", "uncertain": False} for r in results)
