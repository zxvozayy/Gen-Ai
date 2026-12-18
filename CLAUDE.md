# BudgetRoute — Claude için çalışma talimatı

Multi-agent seyahat araştırma asistanı. 4 kişilik üniversite ders projesi. Kullanıcıyla Türkçe konuş; kodda isimler İngilizce, yorumlar Türkçe.

## Oturumun başında

1. Kullanıcıyı tanı: `gh api user --jq .login` çalıştır. `gh` yoksa ya da hesap tabloda değilse adını sor.

   | GitHub | İsim | Görev dosyası | Dal |
   |---|---|---|---|
   | `zxvozayy` | Hasan Özay Yılmaz | `docs/gorevler/HASAN.md` | `hasan-core` |
   | `DeFultt` | Yiğithan Erdoğan | `docs/gorevler/YIGITHAN.md` | `yigithan-travel` |
   | `MehmetAkif1712` | Mehmet Akif | `docs/gorevler/MEHMETAKIF.md` | `mehmetakif-activity` |
   | `fatmanurdurak` | Fatmanur Durak | `docs/gorevler/FATMANUR.md` | `fatmanur-budget-ui` |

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

## Mimari: ajanlar birbiriyle konuşur

Klasör ve dosya rehberi: `docs/MIMARI.md`. Kod basit ve okunur kalsın; yeni katman ya da soyutlama ekleme.

```
preference -> travel -> activity -> budget -> verifier -> advisor -> son
                 ^          |          |
                 +----------+----------+   aktivite "otel uzak", bütçe "pahalı" diye geri gönderir
```

| Ajan | Kimden ne alır | Kime ne söyler |
|---|---|---|
| preference | kullanıcının cümlesi | travel: istek özeti |
| travel | istek; activity/budget itirazı (`Feedback`) | activity: seçtiğim otel; itiraz edene: değiştirdim / bulamadım |
| activity | istek + seçilen otelin konumu | travel: otel gezilecek yerlere uzak (bir kez); budget: program hazır |
| budget | teklifler + seçim | travel: daha ucuz seç; verifier: denetim sonucu |
| verifier | seçilen teklifler | advisor: fiyat satıcıda da aynı mı; kullanıcıya kontrol linkleri |
| advisor | hepsinin sonucu ve konuşması | kullanıcı: son öneri (`Recommendation`) |

- Orkestratör `backend/graph.py` (LangGraph). State: `text, request, offers, selected_ids, places, days, report, recommendation, feedback, retries, rejected, hotel_objection, log, errors`.
- Her mesaj `AgentMessage(agent, text, to)`; arayüz `to` alanını "Ajan → Ajan" diye gösterir.
- Ajanlar birbirini doğrudan çağırmaz; state, `Feedback` ve mesajlarla haberleşir (yalnızca yan etkisiz yardımcı fonksiyonlar ortak kullanılır).
- Bütçe en fazla 2 kez geri gönderir; aktivite en fazla 1 kez. Çözülemeyen sorun son öneride uyarı olarak görünür.

## Değişmez kurallar

1. **LLM sayı üretmez.** Fiyat, saat, adres, koordinat yalnızca araç çıktısından kopyalanır. LLM `id` seçer ve açıklama yazar. Listede olmayan `id` reddedilir.
2. **Uygulama gerçek veriyle çalışır.** `MODE` varsayılanı `live` (`os.environ.get("MODE", "live")`, fonksiyonun içinde oku).
   - `live`: canlı API ya da önbelleği; hata olursa `data/offers/` ve `data/places/` (gerçek kayıtlı veri). `Source.mode` hangisi kullanıldıysa onu yazar.
   - `mock`: **yalnızca testler** (`tests/conftest.py`). İnternet ve LLM yok; `data/test_data/example.json`.
3. **Yalnızca kendi dosyalarını değiştir.** Başka dosyada hata görürsen düzeltme; kullanıcıya, sahibine iletilecek kısa bir not ver.
4. `backend/contracts.py` ortak sözleşmedir. Değişiklik gerekiyorsa önce kullanıcıya söyle, ekip onaylasın, ayrı ve küçük bir PR olsun.
5. `data/test_data/example.json` testlerin dayanağıdır, değiştirme. Yeni veriyi ayrı dosyaya koy (`offers_roma.json`, `places_roma.json`).
6. Anahtarlar yalnızca `.env` dosyasında. Kullanıcıdan anahtarı sohbete yazmasını isteme; dosyaya kendisi koysun. Koda, loga, commit'e yazma.
7. API ayrıntısını hafızadan varsayma; resmi dokümana bak ve gerçek cevabı bir kez görüp ona göre kodla.
8. Skyscanner, Booking gibi siteleri otomatik tarama (kullanım koşulları, bot koruması). Kontrol için link ver.
9. Basit tut. İstenmeyen özellik, katman ya da kütüphane ekleme. Yeni paket gerekiyorsa `requirements.txt` sonuna ekle.

## Sabit değerler

- Kalkış: `ANK` / `IST` ya da `data/origins.json` içindeki bir Türkiye şehri. Varış adları `data/cities.json` yazımıyla.
- `Offer.currency`: yalnızca `EUR` ya da `TRY`.
- `Offer.id`: uçuş `F...`, otel `H...`, benzersiz. `Place.id`: `osm-<osm id>` (örnek veride `P...`).
- `Offer.details` anahtarları (arayüz bunları okur, bilinmeyeni koyma):
  - uçuş: `airline, depart, arrive, return_depart, return_arrive, stops, rating, duration_min, logo, from_code, to_code, via, return_from, return_to, return_via, return_duration_min`
  - otel: `rating, address, checkin, checkout, lat, lon, image, reviews, stars`

## API sözleşmesi (Yiğithan yazar, Fatmanur kullanır)

`POST http://localhost:8000/plan`, gövde `{"text": "...", "previous": <önceki result.request, isteğe bağlı>}` ("bütçe 80 bin olsun" gibi değişiklikler için), cevap `text/event-stream`. CORS: `http://localhost:3000`.

| `event` | `data` (JSON) |
|---|---|
| `message` | `AgentMessage`: `{"agent","text","to"}` |
| `question` | `{"question"}` — eksik bilgi; akış biter |
| `result` | `{"request","offers","selected_ids","places","days","report","recommendation"}` |
| `error` | `{"message"}` |

`result` örneği: `frontend/lib/sample_result.json`.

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

## Canlı denetim

`python -m eval.user_agent` sistemi kullanıcı gibi dener (tek bir şeyi değiştirip cevabın değiştiğine bakar, takip cümleleri yazar, saçmalık arar). LLM ve SerpApi kotası harcar. Ajan davranışını değiştiren her işten sonra çalıştır.

## Bir iş ne zaman biter

Görev dosyasındaki maddeler işaretli, `python -m pytest` geçiyor, `python -m backend.graph` çalışıyor ve yeni davranış için en az bir test var (`tests/test_<ajan>.py`). Denenmeyen şeyi "çalışıyor" diye bildirme.
