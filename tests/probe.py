"""Diagnostic probe for Vosk vocabulary and local speech recognition engines."""
import argparse
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

import commands  # noqa: E402


def main():
    default_samples = Path(os.getenv("TEMP") or tempfile.gettempdir()) / "chakra-hud-synthetic-speech"
    parser = argparse.ArgumentParser(description="Probe Vosk vocabulary and recognize_vosk/recognize on PCM samples.")
    parser.add_argument("--samples", type=Path, default=default_samples, help="Directory containing .pcm fixtures")
    args = parser.parse_args()

    model = commands.vosk_model()
    tokens = (
        "chakra start procedure case mark this frame capture ascending descending "
        "transverse sigmoid colon rectum cecum millimeters correct size to sixteen "
        "confirm finding cancel scratch that read back check prior pathology history "
        "show hide note biopsy taken end review resume close overlay on off"
    ).split()
    vocab_status = {w: model.vosk_model_find_word(w) for w in tokens}
    print("Vosk vocab lookup:", vocab_status)

    samples_dir = args.samples
    if not samples_dir.exists():
        print(f"Samples directory not found (skipping PCM probe): {samples_dir}")
        return 0

    pcms = sorted(samples_dir.glob("*.pcm"))
    if not pcms:
        print(f"No .pcm files found in {samples_dir} (skipping PCM probe)")
        return 0

    ps_decoder = commands.decoder()
    for pcm_path in pcms:
        pcm = pcm_path.read_bytes()
        vosk_res = commands.recognize_vosk(pcm)
        ps_res = commands.recognize(ps_decoder, pcm)
        print(f"{pcm_path.stem}: vosk={vosk_res} | pocketsphinx={ps_res}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
