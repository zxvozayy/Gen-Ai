# Hasan: Orkestratör + Tercih Analisti

Dal: `hasan-core`
Senin dosyaların: `backend/graph.py`, `backend/agents/preference.py`, `backend/llm.py`, `tests/test_preference.py`

## Adımlar
- [ ] 1. `.env` okuma (`python-dotenv`), demo girişinde.
- [ ] 2. `llm.ask_json`'u gerçek anahtarla dene; kota hatasında bekleyip bir kez tekrar dene.
- [ ] 3. Tercih Analisti (`MODE=live`): metinden `TripRequest`. Bugünün tarihini isteme ver, "martta" gibi ifadeler çözülsün. Pydantic hata verirse hatayı LLM'e gösterip bir kez tekrar iste.
- [ ] 4. Kalkış, tarih, gece sayısı ya da bütçe eksikse `raise NeedsInfo("...")`. Uydurma.
- [ ] 5. Şehir yoksa ilgi alanlarına göre `CITIES` içinden seç; gerekçeyi `log`'a yaz.
- [ ] 6. Bir ajan hata verirse akış çökmesin, hata `log`'a yazılsın.

`mock` modda `preference.run` şimdiki sabit sonucu dönmeye devam eder.

## Bitti sayılır
10 farklı cümlenin her birinde doğru `TripRequest` ya da doğru soru.
