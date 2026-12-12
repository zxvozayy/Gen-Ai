# Hasan: Orkestratör + Tercih Analisti

Dal: `hasan-core`
Senin dosyaların: `backend/graph.py`, `backend/agents/preference.py`, `backend/llm.py`, `backend/api.py` (yeni), `tests/test_preference.py`, `tests/test_api.py`

**Önce bunu yap:** `backend/api.py` (adım 1). Fatmanur buna bağlanacak.

## Adımlar
- [ ] 1. `api.py`: FastAPI ile `POST /plan`, `CLAUDE.md`'deki SSE olayları. Mevcut mock akışla çalışsın (`graph.stream`). `fastapi` ve `uvicorn`'u `requirements.txt`'e ekle.
- [ ] 2. `.env` okuma (`python-dotenv`), API ve demo girişinde.
- [ ] 3. `llm.ask_json`'u gerçek anahtarla dene; kota hatasında bekleyip bir kez tekrar dene.
- [ ] 4. Tercih Analisti (`MODE=live`): metinden `TripRequest`. Bugünün tarihini isteme ver, "martta" gibi ifadeler çözülsün. Pydantic hata verirse hatayı LLM'e gösterip bir kez tekrar iste.
- [ ] 5. Kalkış, tarih, gece sayısı ya da bütçe eksikse `raise NeedsInfo("...")`. Uydurma.
- [ ] 6. Şehir yoksa ilgi alanlarına göre `CITIES` içinden seç; gerekçeyi `log`'a yaz.
- [ ] 7. Bir ajan hata verirse `error` olayı dönsün, sunucu çökmesin.

`mock` modda `preference.run` şimdiki sabit sonucu dönmeye devam eder.

## Bitti sayılır
10 farklı cümlenin her birinde doğru `TripRequest` ya da doğru soru; arayüz `/plan` ile plan alıyor.
