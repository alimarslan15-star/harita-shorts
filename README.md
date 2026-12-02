# Harita Shorts

Her gün otomatik olarak bir harita/coğrafya YouTube Shorts videosu üretir.

## Nasıl çalışır?

1. Her sabah 07:17'de (Türkiye saati) GitHub Actions çalışır.
2. `episodes/` klasöründe `done.txt` içinde olmayan ilk bölümü seçer.
3. Her cümleyi Edge TTS ile seslendirir (Ahmet sesi), animasyonu ve altyazıyı sese göre zamanlar.
4. Bitmiş videoyu **Releases** sayfasına koyar. Başlık, açıklama ve etiketler release notunda hazır.
5. Bölümü `done.txt`'ye ekler.

## Videoyu almak

Depo sayfasında sağdaki **Releases** bölümüne gir, en üstteki bölümün `.mp4` dosyasını indir ve YouTube'a yükle.

## Elle çalıştırmak

**Actions** sekmesi → **Günlük Short** → **Run workflow**. Bölüm id'si yazarsan o bölümü (yeniden) üretir, boş bırakırsan sıradakini.

## Saati değiştirmek

`.github/workflows/daily.yml` içindeki `cron` satırı UTC saatidir. Türkiye saati = UTC + 3.
Örnek: `"17 15 * * *"` her gün 18:17.

## Yeni bölüm

`episodes/` klasörüne `008-konu.json` gibi bir dosya eklenir. Her "beat" bir cümledir:
`text` (altyazı, `*vurgu*`), `say` (okunuşu farklıysa), `cam` [boylam, enlem, yakınlık],
`hl` (vurgulanan ülkeler), `labels`, `fx` (ölçü çizgisi, sayaç, dağlar, ok, nehir...).

Harita verisi: Natural Earth (kamu malı).
