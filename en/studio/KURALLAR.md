# Pudding Logic video kuralları (harita kanalından uyarlandı, 28 Aralık 2026)

`python3 check.py` işaretli (✓) maddeleri otomatik denetler; hata varsa video çıkmaz.

- ✓ İlk karede renkli sahne + karakter + en fazla 20 harflik iddia satırları. Hook soru değil, doğrulanmış olmalı.
- ✓ İlk kelime 0,12 sn içinde.
- 2. cümle bağlam değil merak: herkesin bildiği bilgi (yıl, ülke, ad) başa değil sona.
- ✓ Cevap/ad ilk 2 cümlede yok, videonun ortasında.
- Tek ana karakter, gözleri var, baştan sona aynı, ifadesi değişiyor; gerekirse bir rakip.
- Neden-sonuç zinciri; her cümlede ekranda yeni bir olay.
- ✓ 1,5 sn'den uzun durağan görüntü yok. Kamera sürekli hafif yaklaşıyor, vuruşlarda sarsılıyor.
- ✓ Sayı ağırlıklı video 32-43 sn, hikâye 44-56 sn. Turda en fazla bir sayı seslendirilir, diğerleri ekranda.
- Önemli sayı üstte kalıcı sayaçta (`head`).
- ✓ Kapanış en fazla 4,6 sn: tek kelimelik soru + dönüşümlü çağrı (A gönder / B beğen / C kaydet). Logo ekranı yok.
- ✓ Son kare = ilk kare (döngü).
- ✓ Başlık ve açıklama cevabı vermez.
- Format yorgunluğu: aynı arka plan, damga ve açılışı art arda kullanma.
- Her iddia kaynaktan doğrulanır. Korumalı karakter, logo, film müziği yok.

Kurulum: `cat lib.txt <bölüm>/ep.txt > blocks.py`, bölümün `timing.py` ve `rules.json` dosyaları yanına kopyalanır.
kit.py harf seti ve mix.py ses efektleri doorlessai/stickman-video-director deposundan okunur (burada yok).
