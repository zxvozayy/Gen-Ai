# Kişi 3: Aktivite & Rota Ajanı

Dal: `kisi3-activity`
Dosyalar: `backend/agents/activity.py`, yeni `backend/tools/` (osm, wikivoyage, route, weather)

## Sözleşme
`run(request, feedback) -> (places: list[Place], days: list[DayPlan])`

## Yapılacaklar
1. Overpass ile 6 şehrin müze, tarihi yer ve restoranlarını bir kez indir, snapshot yap (sunucu dolu olabilir, bekleyip tekrar dene).
2. Wikivoyage metninden şehir özetini al.
3. LLM `interests` ve `pace`'e göre mekanları `id` ile seçsin, günlere dağıtsın.
4. Aynı günün mekanları birbirine yakın olsun; yürüme süresini `walking_minutes`'a yaz.
5. Tarih yakınsa Open-Meteo'ya bak, yağmurlu güne kapalı mekan koy.
6. `DayPlan.note` içinde fiyat ya da saat yazma.

## Ek görev: ölçüm
`eval/` altında 20 sabit istek. Araçsız tek LLM ile bizim sistemi karşılaştır: kaynakla eşleşen fiyat oranı, bütçeye uyan plan oranı, gerçekte var olan mekan oranı, süre.

## Bitti sayılır
- [ ] Her günde, birbirine yakın mekanlardan bir program
- [ ] Listede olmayan hiçbir mekan planda yok
- [ ] Ölçüm tablosu çıkıyor
