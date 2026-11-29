"""Offline recognizer for the simulator's limited spoken command set."""
from pocketsphinx import Decoder

PRONUNCIATIONS = {
    "chakra": "CH AA K R AH", "chakra(2)": "SH AA K R AH", "chakra(3)": "CH AH K R AH",
    "pichla": "P IH CH L AA", "dikhao": "D IH K HH AW", "aaru": "AA R UW",
    "chhe": "CH EY", "cecum": "S IY K AH M", "millimetres": "M IH L AH M IY T ER Z",
    "sigmoid": "S IH G M OY D", "sessile": "S EH S AY L",
}
GRAMMAR = """#JSGF V1.0;
grammar hud;
public <utterance> = [chakra] <command>;
<command> = start procedure | start case | overlay (on | off) | (mark this frame | capture frame | bookmark frame) [<site>] [<size>] | (correct size [to] | size) <size> | (correct site | site | region) <site> | confirm finding | cancel | scratch that | read back | check [prior] (pathology | history) | pichla report dikhao | show history | hide history | note biopsy taken | confirm note | end procedure | review case | resume procedure | confirm close;
<site> = (ascending | descending | transverse | sigmoid) colon | rectum | cecum;
<size> = <number> [(or | and) <number>] [millimeters | millimetres];
<number> = one | two | three | four | five | six | aaru | chhe | seven | eight | nine | ten | eleven | twelve | thirteen | fourteen | fifteen | sixteen | seventeen | eighteen | nineteen | twenty;
"""
def decoder():
    engine = Decoder(lm=None, loglevel="ERROR")
    for word, phones in PRONUNCIATIONS.items():
        if engine.lookup_word(word) is None:
            engine.add_word(word, phones, False)
    engine.add_jsgf_string("hud", GRAMMAR)
    engine.activate_search("hud")
    return engine

def recognize(engine, audio):
    engine.start_utt()
    engine.process_raw(audio, False, True)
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
import json as _json
from pathlib import Path as _Path
_VOSK_MODEL = None
def vosk_model():
    global _VOSK_MODEL
    if _VOSK_MODEL is None:
        from vosk import Model, SetLogLevel
        SetLogLevel(-1)
        _VOSK_MODEL = Model(str(_Path(__file__).resolve().parent / "vosk-model-small-en-in-0.4"))
    return _VOSK_MODEL
def recognize_vosk(audio):
    from vosk import KaldiRecognizer
    rec = KaldiRecognizer(vosk_model(), 16000)
    rec.SetWords(True)
    rec.AcceptWaveform(bytes(audio))
    res = _json.loads(rec.FinalResult())
    text = (res.get("text") or "").strip().lower()
    toks = text.split()
    if not toks or toks[0] != "chakra":
        return {"text": "", "uncertain": True}
    words = res.get("result") or []
    uncertain = any(w.get("conf", 1.0) < 0.5 for w in words)
    return {"text": text, "uncertain": uncertain}
