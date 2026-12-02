import asyncio, os, edge_tts
TEXT = ("Şili, Güney Amerika'nın batı kıyısında upuzun bir şerit. Kuzeyden güneye yaklaşık dört bin üç yüz "
        "kilometre uzanıyor. Ama ortalama genişliği sadece yüz seksen kilometre. Peki neden böyle?")
VOICES = [("1-ahmet", "tr-TR-AhmetNeural", "+0%", "+0Hz"),
          ("2-emel", "tr-TR-EmelNeural", "+0%", "+0Hz"),
          ("3-andrew", "en-US-AndrewMultilingualNeural", "+0%", "+0Hz"),
          ("4-brian", "en-US-BrianMultilingualNeural", "+0%", "+0Hz"),
          ("5-ava", "en-US-AvaMultilingualNeural", "+0%", "+0Hz"),
          ("6-emma", "en-US-EmmaMultilingualNeural", "+0%", "+0Hz"),
          ("7-florian", "de-DE-FlorianMultilingualNeural", "+0%", "+0Hz"),
          ("8-remy", "fr-FR-RemyMultilingualNeural", "+0%", "+0Hz"),
          ("9-seraphina", "de-DE-SeraphinaMultilingualNeural", "+0%", "+0Hz")]
async def main():
    os.makedirs("samples", exist_ok=True)
    for name, v, r, p in VOICES:
        try:
            await edge_tts.Communicate(TEXT, v, rate=r, pitch=p).save(f"samples/{name}.mp3"); print("ok", name)
        except Exception as e: print("fail", name, e)
asyncio.run(main())
