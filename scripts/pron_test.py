"""Voices pronunciation variants with the owner's cloned voice and reports word durations (faster-whisper)."""
import json, os, re, subprocess, sys
import numpy as np, torch, torchaudio
sys.path.insert(0, os.getcwd())
from chatterbox.mtl_tts import ChatterboxMultilingualTTS
from engine import render as R
V = json.load(open(sys.argv[1], encoding="utf-8"))
os.makedirs("samples", exist_ok=True)
m = ChatterboxMultilingualTTS.from_pretrained(device="cpu")
rep = []
for tag, text, probe in V:
    w = m.generate(text, language_id="tr", audio_prompt_path="voice/ref.wav", exaggeration=0.7, cfg_weight=0.35)
    a = torchaudio.functional.resample(w, m.sr, R.SR)[0].numpy().astype(np.float32)
    a = R._liven(a, 1.07)
    words = R.asr_words(a) or []
    hit = [x for x in words if probe in R._norm(x[2])]
    rep.append(dict(tag=tag, text=text, heard=" ".join(x[2] for x in words),
                    probe_dur=[round(x[1] - x[0], 2) for x in hit], total=round(len(a) / R.SR, 2)))
    torchaudio.save(f"samples/{tag}.wav", torch.from_numpy(a)[None], R.SR)
    print(rep[-1], flush=True)
json.dump(rep, open("samples/report.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
