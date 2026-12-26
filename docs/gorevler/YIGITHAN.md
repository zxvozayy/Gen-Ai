# Yiğithan: Ulaşım & Konaklama Ajanı + API

Dal: `yigithan-travel`
Senin dosyaların: `backend/agents/travel.py`, `backend/tools/serpapi.py`, `backend/tools/cache.py`, `data/offers/offers_*.json`, `tests/test_travel.py`, `backend/api.py` (yeni), `tests/test_api.py`

**Önce API'yi yaz:** Fatmanur'un arayüzü ona bağlanacak.

## API
- [x] A1. `backend/api.py`: FastAPI ile `POST /plan`, `docs/MIMARI.md`'deki SSE olayları. Mevcut mock akışla çalışsın (`build_graph().stream`). `graph.py` Hasan'ın dosyası; yalnızca import et.
- [x] A2. `NeedsInfo` -> `question` olayı, diğer hatalar -> `error` olayı; sunucu çökmesin. CORS açık, `.env` okunsun.
- [x] A3. `fastapi`, `uvicorn`, `python-dotenv`'i `requirements.txt`'e ekle; `tests/test_api.py` yaz.

## Ajan sözleşmesi
`run(request: TripRequest, feedback: Feedback | None) -> (list[Offer], list[str])`
Tam olarak bir uçuş ve bir otel `id`'si seçilir.
Orkestratör `plan(request, feedback) -> (offers, selected_ids, notes)` çağırır; `notes` ajan akışına yazılır (gerekçe, kayıtlı veri uyarısı, kural yedeği). `run` aynı sonucu notsuz döner. Fiyat, gidiş-dönüş, tüm yolcular ve tüm geceler için **toplam**dır.

## Ajan adımları
- [x] 1. SerpApi hesabı, `SERPAPI_KEY` `.env`'e. Ayda 250 arama var.
- [x] 2. Google Flights ve Google Hotels dokümanını oku; her birinden **bir** cevap al, `data/cache/`'e kaydet, kodu o dosyaya karşı yaz. Gidiş-dönüş fiyatının nasıl döndüğünü ve otel fiyatının gecelik mi toplam mı olduğunu cevapta doğrula.
- [x] 3. `cache.py`: aynı sorgu ikinci kez API'ye gitmesin.
- [x] 4. Cevabı `Offer`'a çevir (`details` anahtarları `backend/contracts.py`'de), `source` dolu.
- [x] 5. Yedek zinciri: canlı → cache → snapshot.
- [x] 6. 6 şehir için snapshot al. (Tekrar almak için: `python -m scripts.save_offers`, 12 arama.)
- [x] 7. LLM seçimi: en fazla 10 uçuş ve 10 otel ver, `{"flight_id","hotel_id","reason"}` iste. Geçersiz `id` ya da LLM hatasında kuralla seç.
- [x] 8. `feedback.target == "travel"` ise `feedback.instruction`'a uy ve toplamı `max_total_try` altında tut (kur: `data/daily_costs.json`). Mümkün değilse en ucuz ikiliyi ver.

## Bitti sayılır
İnternet kapalıyken teklif dönüyor; her teklifte `source` var; denetçi itiraz edince seçim değişiyor; arayüz `/plan` ile plan alıyor.

## Ek: yedek SerpApi hesapları
`.env` içinde `SERPAPI_KEY`, `SERPAPI_KEY_2`, `SERPAPI_KEY_3` sırayla denenir. HTTP 401/403/429 (geçersiz anahtar, yetkisiz hesap, arama hakkı bitti ya da saatlik sınır) gelirse sıradaki hesaba geçilir; "sonuç yok" gibi cevaplarda geçilmez. Boş bırakılan satırlar atlanır.
