import os, subprocess, sys
TEXT = ("Şili neden bu kadar uzun ve ince? Cevabı, sandığından çok daha ilginç. Ülke, kuzeyden güneye yaklaşık "
        "dört bin üç yüz kilometre boyunca uzanıyor. Buna karşılık ortalama genişliği yalnızca yüz seksen kilometre civarında.")
os.makedirs("samples", exist_ok=True)
which = sys.argv[1]
if which == "yazgi":
    for v in ["male-01", "male-02", "male-03", "male-04", "female-01", "female-02", "female-03", "female-04"]:
        r = subprocess.run([sys.executable, "-m", "yazgi_tts", TEXT, "-o", f"samples/yazgi-{v}.wav", "--voice", v])
        print(v, r.returncode, flush=True)
elif which == "chatterbox":
    import time, torchaudio
    from chatterbox.mtl_tts import ChatterboxMultilingualTTS
    m = ChatterboxMultilingualTTS.from_pretrained(device="cpu")
    t = time.time()
    wav = m.generate(TEXT, language_id="tr")
    torchaudio.save("samples/chatterbox-tr.wav", wav, m.sr)
    print("chatterbox seconds", time.time() - t, flush=True)
