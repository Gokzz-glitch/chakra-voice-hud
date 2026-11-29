"""Offline recognizer for the simulator's limited spoken command set."""
import threading as _threading
from pocketsphinx import Decoder

_TLS = _threading.local()
_VOSK_MODEL_LOCK = _threading.Lock()

PRONUNCIATIONS = {
    "chakra": "CH AA K R AH", "chakra(2)": "SH AA K R AH", "chakra(3)": "CH AH K R AH",
    "pichla": "P IH CH L AA", "dikhao": "D IH K HH AW", "aaru": "AA R UW",
    "chhe": "CH EY", "cecum": "S IY K AH M", "caecum": "S IY K AH M", "millimetres": "M IH L AH M IY T ER Z",
    "sigmoid": "S IH G M OY D", "sessile": "S EH S AY L",
    "hepatic": "HH AH P AE T IH K", "splenic": "S P L EH N IH K",
    "flexure": "F L EH K SH ER", "ileocecal": "IH L IY OW S IY K AH L",
    "ileum": "IH L IY AH M",
}
GRAMMAR = """#JSGF V1.0;
grammar hud;
public <utterance> = [chakra] <command>;
<command> = verify patient | check patient | patient check | start procedure | start case | overlay (on | off) | (mark this frame | capture frame | bookmark frame) [<site>] [<size>] | (correct size [to] | size) <size> | (correct site | site | region) <site> | confirm finding | undo [last] finding | edit [last] finding | cancel | scratch that | read back | check [prior] (pathology | history) | pichla report dikhao | show history | hide history | note biopsy taken | confirm note | undo [last] note | edit [last] note | end procedure | review case | resume procedure | confirm close;
<site> = (ascending | descending | transverse | sigmoid) colon | (hepatic | splenic) flexure | ileocecal valve | terminal ileum | rectum | cecum | caecum;
<size> = (zero point <number> | <number> [(or | and | point) <number>]) [millimeters | millimetres];
<number> = one | two | three | four | five | six | aaru | chhe | seven | eight | nine | ten | eleven | twelve | thirteen | fourteen | fifteen | sixteen | seventeen | eighteen | nineteen | twenty | thirty | forty | fifty | sixty | seventy | eighty | ninety;
"""
def decoder():
    if getattr(_TLS, "jsgf_cls", None) is Decoder and getattr(_TLS, "jsgf_decoder", None) is not None:
        return _TLS.jsgf_decoder
    engine = Decoder(lm=None, loglevel="ERROR")
    for word, phones in PRONUNCIATIONS.items():
        if engine.lookup_word(word) is None:
            engine.add_word(word, phones, False)
    engine.add_jsgf_string("hud", GRAMMAR)
    engine.activate_search("hud")
    _TLS.jsgf_cls = Decoder
    _TLS.jsgf_decoder = engine
    return engine

def recognize(engine, audio):
    raw = bytes(audio)
    if len(raw) < 320:
        return {"text": "", "uncertain": True}
    engine.start_utt()
    try:
        engine.process_raw(raw, False, True)
    finally:
        engine.end_utt()
    hyp = engine.hyp()
    if hyp is None:
        return {"text": "", "uncertain": True}
    segments = [s for s in engine.seg() if not s.word.startswith(("<", "["))]
    words = [s.word.split("(")[0] for s in segments]
    # A standalone wake word must occur at the beginning of this utterance.
    if not words or words[0] != "chakra" or segments[0].start_frame > 50:
        return {"text": "", "uncertain": True}
    return {"text": " ".join(words), "uncertain": any(s.prob < .4 for s in segments)}


# --- Vosk free-form Indian-English recognizer (local, offline, zero-key) ---
import array as _array
import json as _json
import math as _math
from pathlib import Path as _Path
_VOSK_MODEL = None
def vosk_model():
    global _VOSK_MODEL
    if _VOSK_MODEL is None:
        with _VOSK_MODEL_LOCK:
            if _VOSK_MODEL is None:
                from vosk import Model, SetLogLevel
                SetLogLevel(-1)
                _VOSK_MODEL = Model(str(_Path(__file__).resolve().parent / "vosk-model-small-en-in-0.4"))
    return _VOSK_MODEL

_VOSK_PAYLOAD_GRAMMAR = _json.dumps([
    "verify patient", "check patient", "start procedure", "start case",
    "overlay on", "overlay off",
    "mark this frame", "capture frame",
    "ascending colon", "descending colon", "transverse colon", "colon", "rectum",
    "correct size", "correct size to", "size", "correct site", "site", "region",
    "confirm finding", "undo last finding", "undo finding", "cancel", "scratch that", "read back",
    "check prior pathology", "check prior history", "check pathology", "check history",
    "show history", "hide history",
    "confirm note", "undo last note", "undo note", "end procedure", "review case", "resume procedure", "confirm close",
    "zero", "oh", "point",
    "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty",
    "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety",
    "or", "and", "millimeters",
    "[unk]",
])

_VOSK_OOV_KWS = (
    ("cecum", 1e-5),
    ("sigmoid", 1e-5),
    ("flexure", 1e-5),
    ("ileocecal", 1e-5),
    ("terminal ileum", 1e-5),
    ("bookmark", 1e-5),
    ("pichla", 1e-5),
    ("report dikhao", 1e-5),
)

_VOSK_NUMBERS = frozenset({
    "zero", "oh", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
    "eighteen", "nineteen", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety",
})


def _pcm_rms(raw: bytes) -> float:
    n = len(raw) // 2
    if n <= 0:
        return 0.0
    samples = _array.array("h")
    samples.frombytes(raw[: n * 2])
    return _math.sqrt(sum(s * s for s in samples) / n)


def _kws_decoder(phrase: str, threshold: float):
    if getattr(_TLS, "kws_cls", None) is not Decoder:
        _TLS.kws_cls = Decoder
        _TLS.kws_cache = {}
    cache = _TLS.kws_cache
    key = (phrase, threshold)
    eng = cache.get(key)
    if eng is None:
        eng = Decoder(lm=None, loglevel="ERROR", kws_threshold=threshold)
        for word, phones in PRONUNCIATIONS.items():
            if eng.lookup_word(word) is None:
                eng.add_word(word, phones, False)
        eng.add_keyphrase("kw", phrase)
        eng.activate_search("kw")
        cache[key] = eng
    return eng


def _kws_match(audio, phrase, threshold):
    raw = bytes(audio)
    if len(raw) < 320:
        return []
    eng = _kws_decoder(phrase, threshold)
    eng.start_utt()
    try:
        eng.process_raw(raw, False, True)
    finally:
        eng.end_utt()
    if eng.hyp() is None:
        return []
    return [s for s in eng.seg() if not s.word.startswith(("<", "["))]


def recognize_vosk(audio):
    from vosk import KaldiRecognizer
    raw = bytes(audio)
    if len(raw) < 320:
        return {"text": "", "uncertain": True}
    wake = _kws_match(raw, "chakra", 1e-10)
    if not wake or wake[0].start_frame > 50:
        return {"text": "", "uncertain": True}

    sub = raw[wake[0].end_frame * 320:]
    if len(sub) < 320:
        return {"text": "", "uncertain": True}

    if wake[0].start_frame > 0:
        pre_wake = raw[:wake[0].start_frame * 320]
        if len(pre_wake) >= 320:
            pre_rms = _pcm_rms(pre_wake)
            if pre_rms > 250.0:
                pre_rec = KaldiRecognizer(vosk_model(), 16000)
                pre_rec.AcceptWaveform(pre_wake)
                pre_text = (_json.loads(pre_rec.FinalResult()).get("text") or "").strip()
                if any(t != "[unk]" for t in pre_text.split()):
                    return {"text": "", "uncertain": True}
                sub_rms = _pcm_rms(sub)
                if pre_rms >= 1000.0 or (sub_rms > 0.0 and pre_rms >= 0.45 * sub_rms and pre_rms >= 400.0):
                    return {"text": "", "uncertain": True}

    note_payload = None
    note_kw = _kws_match(raw, "chakra note", 1e-5)
    if note_kw and note_kw[0].start_frame <= 50:
        note_payload = raw[note_kw[0].end_frame * 320:]
    else:
        note_sub = _kws_match(sub, "note", 1e-5)
        if note_sub and note_sub[0].start_frame <= 160:
            confirm_sub = _kws_match(sub, "confirm", 1e-5)
            if not confirm_sub or note_sub[0].start_frame < confirm_sub[0].start_frame:
                pre_sub = sub[:note_sub[0].start_frame * 320]
                if len(pre_sub) < 320:
                    note_payload = sub[note_sub[0].end_frame * 320:]
                else:
                    pre_rec = KaldiRecognizer(vosk_model(), 16000, _VOSK_PAYLOAD_GRAMMAR)
                    pre_rec.AcceptWaveform(pre_sub)
                    pre_text = (_json.loads(pre_rec.FinalResult()).get("text") or "").strip()
                    if not pre_text or pre_text == "[unk]":
                        note_payload = sub[note_sub[0].end_frame * 320:]

    if note_payload is not None:
        if len(note_payload) < 320:
            return {"text": "", "uncertain": True}
        rec = KaldiRecognizer(vosk_model(), 16000)
        rec.SetWords(True)
        rec.AcceptWaveform(note_payload)
        res = _json.loads(rec.FinalResult())
        note_text = (res.get("text") or "").strip().lower()
        words = res.get("result") or []
        if not note_text:
            return {"text": "", "uncertain": True}
        uncertain = any(w.get("conf", 1.0) < 0.5 for w in words)
        return {"text": f"chakra note {note_text}", "uncertain": uncertain}

    for kw, thr in _VOSK_OOV_KWS:
        if _kws_match(sub, kw, thr):
            return recognize(decoder(), raw)

    rec = KaldiRecognizer(vosk_model(), 16000, _VOSK_PAYLOAD_GRAMMAR)
    rec.SetWords(True)
    rec.AcceptWaveform(sub)
    res = _json.loads(rec.FinalResult())
    words = res.get("result") or []
    while words and words[0]["word"] == "[unk]":
        words.pop(0)
    if not words:
        return {"text": "", "uncertain": True}
    toks = [w["word"] for w in words]

    missing_num = any(
        toks[i] == "millimeters" and (i == 0 or toks[i - 1] not in _VOSK_NUMBERS)
        for i in range(len(toks))
    )
    bad_show = any(
        toks[i] == "show" and (i + 1 >= len(toks) or toks[i + 1] != "history")
        for i in range(len(toks))
    )
    dangling_size = toks[-1] in ("size", "to", "or", "and") or (
        toks[-1] == "[unk]" and len(toks) >= 2 and toks[-2] in ("size", "to", "or", "and")
    )
    dangling_site = toks[0] in ("mark", "capture", "bookmark") and (
        toks[-1] in ("colon", "rectum", "cecum")
        or (toks[-1] == "[unk]" and len(toks) >= 2 and toks[-2] in ("colon", "rectum", "cecum"))
    )
    if missing_num or bad_show or dangling_size or dangling_site:
        ps_res = recognize(decoder(), raw)
        ps_toks = ps_res["text"].split()
        if "aaru" in ps_toks or "chhe" in ps_toks:
            return ps_res
        if missing_num or bad_show or dangling_size:
            return {"text": f"chakra {' '.join(toks)}", "uncertain": True}

    uncertain = ("[unk]" in toks) or any(w.get("conf", 1.0) < 0.5 for w in words)
    return {"text": f"chakra {' '.join(toks)}", "uncertain": uncertain}
