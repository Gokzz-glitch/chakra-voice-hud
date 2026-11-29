import os, json
from pathlib import Path
from vosk import Model, KaldiRecognizer, SetLogLevel
SetLogLevel(-1)
root=Path(__file__).resolve().parents[1]
model=Model(str(root/"server/vosk-model-small-en-in-0.4"))
tokens="chakra chakras check chac chock chalk chuck raw rack row ra rah ruh rock truck draw chandra shakira shaker india in the dark doctor end and to two".split()
print({w:model.vosk_model_find_word(w) for w in tokens})
from sys import path
path.insert(0,str(root/"server"))
from app import WORDS
g=["chakra","check raw","chuck raw","check ra","chalk raw","check row","check rock","chuck rock","check rack","[unk]"]
d=Path(os.getenv("TEMP"))/"chakra-hud-synthetic-speech"
for f in sorted(d.glob("*.pcm")):
 print(f.stem)
 for grammar in [None, sorted(set(WORDS)) +g, g+["start procedure","mark this frame ascending colon six millimeters","correct size to sixteen","confirm finding","check prior pathology","end procedure","confirm close"]]:
  rec=KaldiRecognizer(model,16000,json.dumps(grammar)) if grammar else KaldiRecognizer(model,16000)
  rec.SetWords(True)
  rec.AcceptWaveform(f.read_bytes())
  r=json.loads(rec.FinalResult())
  print(r["text"],[(a["word"],round(a["start"],2),round(a["end"],2),round(a["conf"],2)) for a in r.get("result",[])][:5])
