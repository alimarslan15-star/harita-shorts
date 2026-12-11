"""Renders the same text with several Chatterbox settings (owner's cloned voice) for comparison."""
import os, re, subprocess, torch, torchaudio
from chatterbox.mtl_tts import ChatterboxMultilingualTTS
TEXT = ("Söylentiye göre bu ülkenin sınırları, bir geminin top atışlarıyla çizildi. Efsane mi, gerçek mi? "
        "Ülkemiz Gambiya. Afrika anakarasının en küçük ülkesi. Genişliği en geniş yerinde bile kırk sekiz kilometreyi bulmuyor.")
V = [("A", 0.5, 0.5, 1.00, "sentence"), ("B", 0.7, 0.35, 1.07, "sentence"), ("C", 0.85, 0.3, 1.08, "sentence"),
     ("D", 0.7, 0.35, 1.07, "whole"), ("E", 0.6, 0.25, 1.05, "whole")]
os.makedirs("samples", exist_ok=True)
m = ChatterboxMultilingualTTS.from_pretrained(device="cpu")
for tag, ex, cfg, speed, mode in V:
    parts = [TEXT] if mode == "whole" else [x for x in re.split(r"(?<=[.?!])\s+", TEXT) if x]
    outs = []
    for s in parts:
        outs += [m.generate(s, language_id="tr", audio_prompt_path="voice/ref.wav", exaggeration=ex, cfg_weight=cfg), torch.zeros(1, int(m.sr * 0.15))]
    raw = f"samples/{tag}_raw.wav"; torchaudio.save(raw, torch.cat(outs, 1), m.sr)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", raw, "-af",
                    f"atempo={speed},highpass=f=70,acompressor=threshold=-20dB:ratio=3:attack=5:release=80,loudnorm=I=-16:TP=-1.5",
                    f"samples/{tag}.wav"], check=True)
    os.remove(raw); print(tag, "done", flush=True)
