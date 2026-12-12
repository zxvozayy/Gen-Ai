# Kişi 2: Ulaşım & Konaklama Ajanı

Dal: `kisi2-travel`
Dosyalar: `backend/agents/travel.py`, yeni `backend/tools/serpapi.py`, `data/snapshots/`

## Sözleşme
`run(request, feedback) -> (offers: list[Offer], selected_ids: list[str])`
Birer uçuş ve otel seçilir. Fiyat tüm yolcular ve geceler için toplamdır.

## Yapılacaklar
1. SerpApi hesabı aç, anahtarı `.env`'e koy.
2. Google Flights ve Google Hotels cevaplarını `Offer`'a çeviren araç yaz.
3. Her cevabı `data/cache/` altına kaydet; aynı sorgu ikinci kez API'ye gitmesin.
4. 6 şehir için örnek sorguları `data/snapshots/` altına al (ayda 250 arama sınırını unutma).
5. Seçimi LLM yapsın: teklifleri ver, yalnızca `id` ve gerekçe iste. `id` listede yoksa en ucuzu al.
6. `feedback.max_total_try` gelirse uçuş + otel toplamı bunun altında kalmalı; kalamıyorsa en ucuz ikiliyi ver.

## Bitti sayılır
- [ ] İnternet kapalıyken teklif dönüyor
- [ ] Her teklifte `source` dolu (sağlayıcı, link, tarih, mod)
- [ ] Denetçi itiraz edince seçim gerçekten değişiyor
