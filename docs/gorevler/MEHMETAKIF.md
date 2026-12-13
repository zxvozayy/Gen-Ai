# Mehmet Akif: Aktivite & Rota Ajanı + Ölçüm

Dal: `mehmetakif-activity`
Senin dosyaların: `backend/agents/activity.py`, `backend/tools/osm.py`, `places_filter.py`, `hours.py`, `wikivoyage.py`, `route.py`, `weather.py`, `scripts/download_places.py`, `data/places/places_*.json`, `eval/` (`user_agent.py` hariç), `tests/test_activity.py`

## Sözleşme
`run(request, feedback, hotel=None, arrive=None, depart=None) -> (list[Place], list[DayPlan])`
Gün sayısı `request.nights + 1`. `place_ids` yalnızca dönen `places` içinden.
`arrive` / `depart`: seçilen uçuşun `details["arrive"]` ve `details["return_depart"]` değerleri
("2027-01-11 12:10"). Verilirse akşam varılan ilk gün ve sabah dönülen son gün boş, öğleden sonra
varılan / öğleden sonra dönülen gün yarım planlanır. Verilmezse her gün tam gündür.

## Adımlar
- [x] 1. Overpass'tan 6 şehrin müze, tarihi yer ve restoranlarını **bir kez** indir, snapshot yap. Sunucu dolu olabilir: bekleyerek tekrar dene. İsteğe genel bir `User-Agent` koy.
  - Hedef artık bütün dünya: herhangi bir şehir istenebilir.
    Snapshot'lar: `python -m scripts.download_places --all` (bütün başkentler + turistik şehirler, ~300;
    kaldığı yerden devam eder). "Vienna", "Wien", "Viyana" aynı dosyayı bulur (`places_index.json`).
    Ajanın Gemini cevapları `data/cache/llm/` altında saklanır; aynı soru ikinci kez sorulmaz.
  - Sıra artık: repodaki şehir dosyası -> önbellek -> canlı (sonuç makineden makineye değişmesin).
  - Yeni kategoriler: gece hayatı, alışveriş (AVM, çarşı), sanat (galeri, sanat merkezi).
    Her mekanda `part_of` (Wikidata P361/P276) ve OSM `opening_hours` var (dosya `schema: 3`).
    Toplu indirme eski dosyaları bu alanlarla yükseltir; elle üretilmiş dosyaların mekanlarına dokunmaz.
- [x] 2. Adı olmayan kayıtları ele; şehir başına makul sayıda (ör. 40) popüler mekan bırak (`wikidata` etiketi iyi bir süzgeç).
- [x] 3. Wikivoyage'dan şehir özeti.
- [x] 4. LLM `interests` ve `pace`'e göre `id` seçsin (günde: relaxed 2, normal 3, busy 4).
- [x] 5. Aynı günün mekanları yakın olsun; sırala, yürüme süresini `walking_minutes`'a yaz (OpenRouteService; yoksa kuş uçuşu mesafeden tahmin).
- [x] 6. Tarih tahmin aralığındaysa Open-Meteo; yağmurlu güne kapalı mekan.
- [x] 7. `note` alanında fiyat ve saat olmasın.
  - Notlar mekanın Wikidata açıklamasından beslenir; açıklamada olmayan iddia yazılmaz.
- [x] Ek iyileştirmeler (ölçümle birlikte):
  - Bir başkasının parçası olan mekan (Raffaello Odaları / Vatikan Müzeleri) aynı planda tekrar edilmez.
  - Müze kapalı olduğu güne konmaz (OSM `opening_hours`); kalıcı olarak kapalı mekan önerilmez.
  - Yürüme süresi gerçek yaya yolundan (FOSSGIS OSRM, plan başına bir istek, önbellekli); olmazsa kuş uçuşu.
  - Yemek, günün ortasına en az sapma yaratan yere girer.
  - Günler ziyaret süresine göre dengelenir (iki büyük müze aynı güne yığılmaz); günlük sayı değişmez.
  - Şehrin en ünlü birkaç yeri planda kalır; her ilgi alanına en az bir mekan düşer.
- [x] 8. `eval/`: 20 sabit istek. Araçsız tek LLM ile sistemimizi karşılaştır: kaynakla eşleşen fiyat oranı, bütçeye uyan plan, gerçekte var olan mekan, süre. Sonuç `eval/results.md`.
  - İstekler ekibin 6 şehrinde; uçuş/otel kayıtlı SerpApi verisinden (`--live-prices` ile canlı).
  - Ek ölçütler: ünlü yer kapsamı, gün içi yürüyüş (düz bölmeye göre), ilgi alanı, kapalı gün, parça tekrarı.

## Bitti sayılır
Her günde birbirine yakın mekanlar; uydurma mekan yok; ölçüm tablosu var.
