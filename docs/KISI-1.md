# Kişi 1: Orkestratör + Tercih Analisti

Dal: `kisi1-core`
Dosyalar: `backend/graph.py`, `backend/agents/preference.py`, `backend/llm.py`, `backend/contracts.py`, yeni `backend/api.py`

## Ajanın: Tercih Analisti
- **Girdi:** kullanıcının cümlesi. **Çıktı:** `TripRequest`.
- `llm.ask_json` ile alanları çıkar, sonucu Pydantic ile doğrula; hatalıysa bir kez daha sor.
- Bütçe, tarih ya da kalkış yeri eksikse uydurma, kullanıcıya soru döndür.
- Şehir söylenmemişse ilgi alanlarına göre kapsamdaki 6 şehirden birini gerekçesiyle öner.

## Orkestratör
- `MODE=mock|live` ayarı ve `.env` okuma.
- Ajan hata verirse akış çökmesin, `log`'a yazılsın.
- FastAPI: `POST /plan` isteği alır, `log` satırlarını SSE ile canlı yollar, sonunda planın tamamını verir. Kişi 4 ile JSON şeklini baştan konuşun.

## Bitti sayılır
- [ ] 10 farklı cümlenin 10'unda doğru `TripRequest` ya da doğru soru
- [ ] Eksik bilgi ve API hatası akışı çökertmiyor
- [ ] Arayüz `POST /plan` ile plan alabiliyor
