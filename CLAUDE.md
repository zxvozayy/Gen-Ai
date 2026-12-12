# BütçeRota — Claude için çalışma talimatı

Multi-agent seyahat araştırma asistanı. 4 kişilik üniversite ders projesi. Kullanıcıyla Türkçe konuş; kodda isimler İngilizce, yorumlar Türkçe.

## Oturumun başında

1. Kullanıcıyı tanı: `gh api user --jq .login` çalıştır. `gh` yoksa ya da hesap tabloda değilse adını sor.

   | GitHub | İsim | Görev dosyası | Dal |
   |---|---|---|---|
   | `zxvozayy` | Hasan Özay Yılmaz | `docs/HASAN.md` | `hasan-core` |
   | `DeFultt` | Yiğithan Erdoğan | `docs/YIGITHAN.md` | `yigithan-travel` |
   | `MehmetAkif1712` | Mehmet Akif | `docs/MEHMETAKIF.md` | `mehmetakif-activity` |
   | `fatmanurdurak` | Fatmanur Durak | `docs/FATMANUR.md` | `fatmanur-budget-ui` |

2. Kendi görev dosyasını oku. Yalnızca o görevi yap.
3. Kurulumu doğrula:
   ```
   git switch main && git pull
   git switch <dal-adı>        # yoksa: git switch -c <dal-adı>
   python -m pip install -r requirements.txt
   python -m backend.graph
   python -m pytest
   ```
   Demo ya da test başlamadan önce kırıksa kullanıcıya söyle, üstüne kod yazma.
4. Görev dosyasındaki ilk bitmemiş adımdan başla. Her adımdan sonra çalıştırıp göster.

## Mimari

```
preference -> (travel || activity) -> budget -> [itiraz varsa travel/activity] -> budget -> son
```

- Orkestratör `backend/graph.py` (LangGraph). `travel` ve `activity` için `plan()` çağırır: sonuç + ajan akışına yazılacak notlar. State alanları: `text, request, offers, selected_ids, places, days, report, feedback, retries, log`.
- Ajanlar birbirini doğrudan import etmez; yalnızca state ve `backend/contracts.py` tipleriyle konuşur.
- Denetçi en fazla 2 kez geri gönderir. Sonunda hâlâ aşım varsa rapor bunu açıkça söyler.

## Değişmez kurallar

1. **LLM sayı üretmez.** Fiyat, saat, adres, koordinat yalnızca araç çıktısından kopyalanır. LLM `id` seçer ve açıklama yazar. Listede olmayan `id` reddedilir.
2. **Uygulama gerçek veriyle çalışır.** `MODE` varsayılanı `live` (`os.environ.get("MODE", "live")`, fonksiyonun içinde oku).
   - `live`: canlı API ya da önbelleği; hata olursa `data/snapshots/` (gerçek kayıtlı veri). `Source.mode` hangisi kullanıldıysa onu yazar.
   - `mock`: **yalnızca testler** (`tests/conftest.py`). İnternet ve LLM yok; `data/snapshots/example.json`.
3. **Yalnızca kendi dosyalarını değiştir.** Başka dosyada hata görürsen düzeltme; kullanıcıya, sahibine iletilecek kısa bir not ver.
4. `backend/contracts.py` ortak sözleşmedir. Değişiklik gerekiyorsa önce kullanıcıya söyle, ekip onaylasın, ayrı ve küçük bir PR olsun.
5. `data/snapshots/example.json` testlerin dayanağıdır, değiştirme. Yeni veriyi ayrı dosyaya koy (`offers_roma.json`, `places_roma.json`).
6. Anahtarlar yalnızca `.env` dosyasında. Kullanıcıdan anahtarı sohbete yazmasını isteme; dosyaya kendisi koysun. Koda, loga, commit'e yazma.
7. API ayrıntısını hafızadan varsayma; resmi dokümana bak ve gerçek cevabı bir kez görüp ona göre kodla.
8. Basit tut. İstenmeyen özellik, katman ya da kütüphane ekleme. Yeni paket gerekiyorsa `requirements.txt` sonuna ekle.

## Sabit değerler

- Kalkış `ANK` / `IST`. Şehir adları `contracts.CITIES` içindeki yazımla birebir aynı.
- `Offer.currency`: yalnızca `EUR` ya da `TRY`.
- `Offer.id`: uçuş `F...`, otel `H...`, benzersiz. `Place.id`: `osm-<osm id>` (örnek veride `P...`).
- `Offer.details` anahtarları (arayüz bunları okur, bilinmeyeni koyma):
  - uçuş: `airline, depart, arrive, return_depart, return_arrive, stops, rating`
  - otel: `rating, address, checkin, checkout, lat, lon`

## API sözleşmesi (Yiğithan yazar, Fatmanur kullanır)

`POST http://localhost:8000/plan`, gövde `{"text": "..."}`, cevap `text/event-stream`. CORS: `http://localhost:3000`.

| `event` | `data` (JSON) |
|---|---|
| `message` | `AgentMessage`: `{"agent","text"}` |
| `question` | `{"question"}` — eksik bilgi; akış biter |
| `result` | `{"request","offers","selected_ids","places","days","report"}` |
| `error` | `{"message"}` |

`result` örneği: `data/sample_result.json`.

- `question`: `build_graph()` çağrısı `NeedsInfo` fırlatır, soru `.question` alanında. Kullanıcı cevaplayınca arayüz önceki metinle cevabı birleştirip yeni bir `/plan` isteği atar.
- `error`: ajan hataları fırlatılmaz; son state'te `errors` listesi doluysa `result` yerine `error` gönderilir. Hata satırları zaten `log` içinde `message` olarak akar.

## LLM kullanımı

`from backend.llm import ask_json` → `ask_json(system, user) -> dict`. Ortam: `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`.
Ekip modeli: **Gemini ücretsiz katmanı, `gemini-3.5-flash-lite`** (12 Aralık 2026 denemesi: 10 cümlede 10/10, ~1 sn). `gemini-3.5-flash` bu denemede ~10 kat yavaştı ve zaman aşımına düştü; `gemini-2.5-flash` yeni kullanıcılara kapalı. Anahtar: aistudio.google.com → Get API key (faturalandırma bağlama).
Cevabı her zaman Pydantic ya da `id` listesiyle doğrula. LLM hata verirse kurala dayalı bir yedek seçim yap.

## Git

- Kendi dalında küçük commit'ler. `main`'e doğrudan push yok, `--force` yok.
- Commit, push ve PR açmadan önce kullanıcıya sor.
- PR öncesi: `git fetch && git merge origin/main`, sonra `python -m pytest`.
- PR'ı başka bir ekip üyesi inceleyip birleştirir.

## Bir iş ne zaman biter

Görev dosyasındaki maddeler işaretli, `python -m pytest` geçiyor, `python -m backend.graph` çalışıyor ve yeni davranış için en az bir test var (`tests/test_<ajan>.py`). Denenmeyen şeyi "çalışıyor" diye bildirme.
