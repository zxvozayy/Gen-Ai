# Mehmet Akif: Aktivite & Rota Ajanı + Ölçüm

Dal: `mehmetakif-activity`
Senin dosyaların: `backend/agents/activity.py`, `backend/tools/osm.py`, `wikivoyage.py`, `route.py`, `weather.py`, `data/snapshots/places_*.json`, `eval/`, `tests/test_activity.py`

## Sözleşme
`run(request, feedback) -> (list[Place], list[DayPlan])`
Gün sayısı `request.nights + 1`. `place_ids` yalnızca dönen `places` içinden.

> **Güncelleme (12 Aralık):** ajan gerçek OpenStreetMap verisiyle yazıldı (`activity.py`, `tools/osm.py`, `tools/weather.py`,
> `tests/test_activity.py`). Başlamadan `git pull` yap. Sana kalan: 3 (Wikivoyage özeti) ve 8 (ölçüm deneyi).
> Yürüme süresi şimdilik kuş uçuşu tahmini.

## Adımlar
- [x] 1. Overpass'tan 6 şehrin müze, tarihi yer ve restoranlarını **bir kez** indir, snapshot yap. Sunucu dolu olabilir: bekleyerek tekrar dene. İsteğe genel bir `User-Agent` koy.
- [x] 2. Adı olmayan kayıtları ele; şehir başına makul sayıda (ör. 40) popüler mekan bırak (`wikidata` etiketi iyi bir süzgeç).
- [ ] 3. Wikivoyage'dan şehir özeti.
- [x] 4. LLM `interests` ve `pace`'e göre `id` seçsin (günde: relaxed 2, normal 3, busy 4).
- [x] 5. Aynı günün mekanları yakın olsun; sırala, yürüme süresini `walking_minutes`'a yaz (OpenRouteService; yoksa kuş uçuşu mesafeden tahmin).
- [x] 6. Tarih tahmin aralığındaysa Open-Meteo; yağmurlu güne kapalı mekan.
- [x] 7. `note` alanında fiyat ve saat olmasın.
- [ ] 8. `eval/`: 20 sabit istek. Araçsız tek LLM ile sistemimizi karşılaştır: kaynakla eşleşen fiyat oranı, bütçeye uyan plan, gerçekte var olan mekan, süre. Sonuç `eval/results.md`.

## Bitti sayılır
Her günde birbirine yakın mekanlar; uydurma mekan yok; ölçüm tablosu var.
