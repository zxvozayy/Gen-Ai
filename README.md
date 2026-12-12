# BütçeRota: Multi-Agent Seyahat Araştırma Asistanı

> "Ankara'dan 4 gece Roma, 40.000 TL, müze ve yemek seviyorum."

Ajanlar uçuş, otel ve gezilecek yerleri araştırır, birbirini denetler ve **her fiyatın kaynağı görünen** bir plan çıkarır.

## Arkadaşlar, buradan başlayın

```
git clone https://github.com/zxvozayy/Gen-Ai.git
cd Gen-Ai
claude
```

Claude'a yazın: **"Başlayalım."**
Claude sizi GitHub hesabınızdan tanır, görev dosyanızı açıp ilk adımdan başlar.

## Ajanlar

| Ajan | Kararı | Araçları | Sahibi |
|---|---|---|---|
| Tercih Analisti | Metinden ne isteniyor, eksik ne, hangi şehir | LLM | [Hasan](docs/HASAN.md) |
| Ulaşım & Konaklama | Hangi uçuş ve otel | SerpApi, önbellek | [Yiğithan](docs/YIGITHAN.md) (+ API) |
| Aktivite & Rota | Hangi mekan, hangi gün, hangi sırayla | OpenStreetMap, Wikivoyage, rota, hava | [Mehmet Akif](docs/MEHMETAKIF.md) |
| Bütçe Denetçisi | Plan kabul mü, kime ne için geri dönecek | Hesap kodu, kur | [Fatmanur](docs/FATMANUR.md) |

**Doğrulama Ajanı** seçilen uçuşun satıcıdaki fiyatını kontrol eder, Skyscanner ve Google Flights linki verir.
Sonuncu ajan **Öneri Ajanı**: diğerlerinin sonuçlarını ve konuşmalarını okuyup son öneriyi verir.

```
Tercih -> Ulaşım -> Aktivite -> Bütçe -> Doğrulama -> Öneri
            ^          |          |
            +----------+----------+   "otel uzak" / "bu pahalı" itirazları
```

**Neden multi-agent:** her ajanın kendi görevi, verisi ve kararı var; birbirine adresli mesaj gönderiyor, başka ajanın kararına itiraz edebiliyor ve son karar hepsinin çıktısından kuruluyor. Orkestratör: `backend/graph.py`.

**Temel kural:** LLM fiyat, saat ve adres yazmaz. Araç çıktısındaki kaydın `id` değerini seçer; sayıları kod kopyalar.

## Kurulum

```
git pull
python -m pip install -r requirements.txt
```

`.env.example` dosyasını `.env` olarak kopyalayın ve anahtarları yazın (`.env` git'e girmez):

| Değişken | Nereden | Olmazsa ne olur |
|---|---|---|
| `LLM_API_KEY` | aistudio.google.com → Get API key (ücretsiz) | Ajanlar metni anlayamaz |
| `SERPAPI_KEY` | serpapi.com (ücretsiz, ayda 250 arama) | Uçuş/otel için kayıtlı veri kullanılır, akışta yazar |

```
frontend\baslat.bat          # API + arayüz (çift tıkla), http://localhost:3000
python -m backend.graph "Ankara'dan 11 Ocak'ta 4 gece Roma, 60 bin TL, müze ve yemek"
python -m pytest             # testler: internete ve LLM'e çıkmaz
python -m eval.user_agent    # canlı denetim: sistemi kullanıcı gibi dener (kota harcar)
```

Her yeni seyahat sorgusu 2 SerpApi araması harcar; aynı sorgu `data/cache/`'ten okunur.

## Kapsam (ilk sürüm)

- Kalkış: İstanbul, Ankara
- Varış: Roma, Barselona, Belgrad, Saraybosna, Budapeşte, Tiflis
- 2-7 gece, ekonomi uçuş, rezervasyon yok

## Veri kaynakları

| Veri | Kaynak |
|---|---|
| Uçuş, otel | SerpApi (Google Flights / Hotels); yedek: `data/snapshots/offers_*.json` |
| Mekanlar | OpenStreetMap (ODbL), Wikidata, Wikivoyage; `data/snapshots/places_*.json` |
| Hava | Open-Meteo (yalnızca 16 gün içindeki tarihler) |
| Döviz | Frankfurter |
| Günlük harcama | Numbeo, `data/daily_costs.json` (kaynak ve tarih dosyada) |
| Yürüme süresi | `backend/tools/route.py` |

## Birlikte çalışma kuralları

1. Herkes kendi dalında: `hasan-core`, `yigithan-travel`, `mehmetakif-activity`, `fatmanur-budget-ui`.
2. `main`'e yalnızca pull request ile; önce `python -m pytest` geçmeli.
3. `backend/contracts.py` ortak sözleşmedir; değişiklik ekibe sorulur.
4. Başkasının dosyasını değiştirme, sahibine söyle.
5. `.env` asla git'e girmez.
6. Testler `mock` modda çalışır; uygulama `live` modda gerçek veriyle çalışır.

## Kalan işler

- Ölçüm deneyinin sonuçları: `eval/run.py` (Mehmet Akif)
- Uçuşlarda dönüş saatleri (Yiğithan)
