# Kişi 4: Bütçe Denetçisi + Arayüz

Dal: `kisi4-budget-ui`
Dosyalar: `backend/agents/budget.py`, `data/daily_costs.json`, yeni `frontend/`

## Ajanın: Bütçe Denetçisi
`run(request, offers, selected_ids) -> (BudgetReport, Feedback | None)`

1. Hesap kodda kalır (hazır).
2. `daily_costs.json`'u 6 şehir için kaynaklı değerlerle doldur; kuru Frankfurter'dan al.
3. LLM itiraz kararını versin: hangi ajan, hangi talimat. Aktivite ajanına da dönebilir ("ücretli mekanları azalt").
4. Sorunsuz planda bütçe payı küçükse uyar.

## Arayüz (Next.js + Tailwind)
- İstek kutusu ve örnek cümleler
- Ajanların canlı akışı (itiraz satırı dikkat çeksin, demonun en iyi anı)
- Bütçe çubuğu, uçuş ve otel kartları, kaynak linki ve veri tarihi
- Günlük program ve harita (Leaflet + OpenStreetMap)
- `mode: mock` veride görünür "örnek veri" etiketi

Kişi 1'in API'si hazır olana kadar sabit bir JSON dosyasıyla çalış.

## Bitti sayılır
- [ ] Aşım, uydurma `id` ve eksik teklif yakalanıyor
- [ ] Telefon ekranında da düzgün
- [ ] Gerçek API'ye geçince ekran kodu değişmiyor
