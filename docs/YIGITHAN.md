# Yiğithan: Ulaşım & Konaklama Ajanı

Dal: `yigithan-travel`
Senin dosyaların: `backend/agents/travel.py`, `backend/tools/serpapi.py`, `backend/tools/cache.py`, `data/snapshots/offers_*.json`, `tests/test_travel.py`

## Sözleşme
`run(request: TripRequest, feedback: Feedback | None) -> (list[Offer], list[str])`
Tam olarak bir uçuş ve bir otel `id`'si seçilir. Fiyat, gidiş-dönüş, tüm yolcular ve tüm geceler için **toplam**dır.

## Adımlar
- [ ] 1. SerpApi hesabı, `SERPAPI_KEY` `.env`'e. Ayda 250 arama var.
- [ ] 2. Google Flights ve Google Hotels dokümanını oku; her birinden **bir** cevap al, `data/cache/`'e kaydet, kodu o dosyaya karşı yaz. Gidiş-dönüş fiyatının nasıl döndüğünü ve otel fiyatının gecelik mi toplam mı olduğunu cevapta doğrula.
- [ ] 3. `cache.py`: aynı sorgu ikinci kez API'ye gitmesin.
- [ ] 4. Cevabı `Offer`'a çevir (`details` anahtarları `CLAUDE.md`'de), `source` dolu.
- [ ] 5. Yedek zinciri: canlı → cache → snapshot.
- [ ] 6. 6 şehir için snapshot al.
- [ ] 7. LLM seçimi: en fazla 10 uçuş ve 10 otel ver, `{"flight_id","hotel_id","reason"}` iste. Geçersiz `id` ya da LLM hatasında kuralla seç.
- [ ] 8. `feedback.target == "travel"` ise `feedback.instruction`'a uy ve toplamı `max_total_try` altında tut (kur: `data/daily_costs.json`). Mümkün değilse en ucuz ikiliyi ver.

## Bitti sayılır
İnternet kapalıyken teklif dönüyor; her teklifte `source` var; denetçi itiraz edince seçim değişiyor.
