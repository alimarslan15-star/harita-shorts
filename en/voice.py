"""English narration in the owner's cloned voice, one wav per beat plus word timings."""
import json, math, os, re, sys, torch, torchaudio
sys.path.insert(0, os.getcwd())
kind, ep = sys.argv[1], sys.argv[2]
part = [int(x) for x in sys.argv[3].split(",")] if len(sys.argv) > 3 else None  # beats to speak, from 1
beats = json.load(open(ep)); os.makedirs("samples", exist_ok=True)
torch.manual_seed(7 + (part[0] if part else 0))
if kind == "mtl":
    try:
        from engine.render import _fix_chatterbox_cutoff; _fix_chatterbox_cutoff()
    except Exception as e: print("fix skipped", e)
    from chatterbox.mtl_tts import ChatterboxMultilingualTTS as M; kw = dict(language_id="en")
else:
    from chatterbox.tts import ChatterboxTTS as M; kw = {}
m = M.from_pretrained(device="cpu")
from faster_whisper import WhisperModel
w = WhisperModel("small.en", device="cpu", compute_type="int8")
norm = lambda s: re.sub(r"[^a-z0-9 ]", "", s.lower().replace("-", " ")).split()
rep = []
for i, t in enumerate(beats):
    if part and i + 1 not in part: continue
    best = None
    for take in range(3):
        a = m.generate(t, audio_prompt_path="voice/ref.wav", exaggeration=0.55, cfg_weight=0.4, **kw)
        f = f"samples/{kind}-{i+1}-{take}.wav"; torchaudio.save(f, a, m.sr)
        segs, _ = w.transcribe(f, word_timestamps=True, beam_size=5)
        ws = [(round(x.start, 3), round(x.end, 3), x.word.strip()) for s in segs for x in s.words]
        heard, dur = " ".join(x[2] for x in ws), a.shape[1] / m.sr
        want, got = set(norm(t)), set(norm(heard))
        score = len(want & got) / len(want)
        rate = dur / len(t.split())
        rep.append(dict(beat=i+1, take=take, file=os.path.basename(f), dur=round(dur, 2), score=round(score, 2), rate=round(rate, 3), heard=heard, words=ws))
        print(kind, i+1, take, round(dur, 2), round(score, 2), heard, flush=True)
        if not part and take >= 1 and score > .85 and .28 < rate < .5: break
json.dump(rep, open(f"samples/{kind}{part[0] if part else str()}.json", "w"), indent=1)
