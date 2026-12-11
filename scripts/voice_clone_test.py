"""Generates a test narration in the owner's cloned voice (Chatterbox Multilingual, MIT)."""
import os, re, time, torch, torchaudio
from chatterbox.mtl_tts import ChatterboxMultilingualTTS
TEXT = ("Şili neden bu kadar uzun ve ince? Cevabı, sandığından çok daha ilginç. "
        "Ülke, kuzeyden güneye yaklaşık dört bin üç yüz kilometre boyunca uzanıyor. "
        "Buna karşılık ortalama genişliği yalnızca yüz seksen kilometre civarında. "
        "Peki sence bunun sebebi ne? Cevap, doğudaki dağlarda saklı.")
os.makedirs("samples", exist_ok=True)
m = ChatterboxMultilingualTTS.from_pretrained(device="cpu")
for tag, ex, cfg in [("dogal", 0.5, 0.5), ("canli", 0.7, 0.4)]:
    t = time.time(); parts = []
    for s in re.split(r"(?<=[.?!])\s+", TEXT):
        wav = m.generate(s, language_id="tr", audio_prompt_path="voice/ref.wav", exaggeration=ex, cfg_weight=cfg)
        parts += [wav, torch.zeros(1, int(m.sr * 0.25))]
    torchaudio.save(f"samples/klon-{tag}.wav", torch.cat(parts, dim=1), m.sr)
    print(tag, "seconds", round(time.time() - t, 1), flush=True)
