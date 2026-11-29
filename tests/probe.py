"""Diagnostic probe for Vosk vocabulary and local speech recognition engines."""
import argparse
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

import commands  # noqa: E402

EXPECTED_CORE = {
    "room": ("", True),
    "unaddressed": ("", True),
    "start": ("chakra start procedure", False),
    "frame": ("chakra mark this frame ascending colon six millimeters", False),
    "correct": ("chakra correct size to sixteen", False),
    "confirm": ("chakra confirm finding", False),
    "history": ("chakra check prior pathology", False),
    "end": ("chakra end procedure", False),
    "close": ("chakra confirm close", False),
}


def main():
    default_samples = Path(os.getenv("TEMP") or tempfile.gettempdir()) / "chakra-hud-synthetic-speech"
    parser = argparse.ArgumentParser(description="Probe Vosk vocabulary and recognize_vosk/recognize on PCM samples.")
    parser.add_argument("--samples", type=Path, default=default_samples, help="Directory containing .pcm fixtures")
    parser.add_argument("--allow-empty", action="store_true", help="Exit 0 even if samples dir has no .pcm files")
    args = parser.parse_args()

    model = commands.vosk_model()
    tokens = (
        "chakra start procedure case mark this frame capture bookmark ascending descending "
        "transverse sigmoid colon rectum cecum caecum hepatic splenic flexure ileocecal valve "
        "terminal ileum millimeters millimetres correct size to sixteen twenty thirty forty fifty "
        "sixty seventy eighty ninety point aaru chhe aru che pichla dikhao report verify patient "
        "undo confirm finding cancel scratch that read back check prior pathology history "
        "show hide note biopsy taken end review resume close overlay on off"
    ).split()
    vocab_status = {w: model.vosk_model_find_word(w) for w in tokens}
    print("Vosk vocab lookup:", vocab_status)

    samples_dir = args.samples
    if not samples_dir.exists():
        print(f"Samples directory not found: {samples_dir}", file=sys.stderr)
        return 0 if args.allow_empty else 2

    pcms = {p.stem: p for p in sorted(samples_dir.glob("*.pcm"))}
    if not pcms:
        print(f"No .pcm files found in {samples_dir}", file=sys.stderr)
        return 0 if args.allow_empty else 2

    ps_decoder = commands.decoder()
    failures = []
    for key, (exp_text, exp_uncertain) in EXPECTED_CORE.items():
        if key not in pcms:
            failures.append(f"Missing core sample: {key}.pcm")
            continue
        pcm = pcms[key].read_bytes()
        vosk_res = commands.recognize_vosk(pcm)
        ps_res = commands.recognize(ps_decoder, pcm)
        print(f"{key}: vosk={vosk_res} | pocketsphinx={ps_res}")
        if (vosk_res.get("text"), vosk_res.get("uncertain")) != (exp_text, exp_uncertain):
            failures.append(f"Vosk mismatch on {key}: got {vosk_res}, expected ({exp_text!r}, {exp_uncertain})")
        if (ps_res.get("text"), ps_res.get("uncertain")) != (exp_text, exp_uncertain):
            failures.append(f"PocketSphinx mismatch on {key}: got {ps_res}, expected ({exp_text!r}, {exp_uncertain})")

    for stem, pcm_path in pcms.items():
        if stem in EXPECTED_CORE:
            continue
        pcm = pcm_path.read_bytes()
        vosk_res = commands.recognize_vosk(pcm)
        ps_res = commands.recognize(ps_decoder, pcm)
        print(f"{stem}: vosk={vosk_res} | pocketsphinx={ps_res}")

    if failures:
        for msg in failures:
            print("FAIL:", msg, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
