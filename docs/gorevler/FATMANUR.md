# Fatmanur: Bütçe Denetçisi + Arayüz

Dal: `fatmanur-budget-ui`
Senin dosyaların: `backend/agents/budget.py`, `data/daily_costs.json`, `frontend/`, `tests/test_budget.py`

## Ajan sözleşmesi
`run(request, offers, selected_ids) -> (BudgetReport, Feedback | None)`

## Adımlar: ajan
- [x] 1. `daily_costs.json`: 6 şehrin hepsi, kaynak linki ve tarihiyle. Şu an yalnızca Roma var ve değer örnek; başka şehirde kod hata verir.
- [x] 2. `MODE=live` ise kur Frankfurter'dan, hata olursa dosyadaki kur.
- [x] 3. LLM itiraz talimatını yazsın (hesap ve `max_total_try` kodda kalır). Aktivite ücretleri hesaba girmediği için şimdilik hedef `travel`.

## Adımlar: arayüz (Next.js + Tailwind, `frontend/`)
- [x] 4. `frontend/lib/sample_result.json` ile ekranlar: istek kutusu, ajan akışı, bütçe çubuğu, uçuş ve otel kartı (kaynak + tarih), günlük program.
- [x] 5. Harita: Leaflet + OpenStreetMap.
- [x] 6. `source.mode == "mock"` ise görünür "örnek veri" etiketi.
- [x] 7. Yiğithan'ın `/plan` API'sine bağlan; `question` olayında soruyu göster.
- [x] 8. Denetçinin itiraz satırı akışta dikkat çeksin (demonun en iyi anı).

## Bitti sayılır
Aşım, uydurma `id` ve eksik teklif yakalanıyor; telefon ekranında düzgün; gerçek veriye geçince ekran kodu değişmiyor.
