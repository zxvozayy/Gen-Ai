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

Bunları **orkestratör** (`backend/graph.py`, Hasan) yönetir:

```
Tercih Analisti
   |--> Ulaşım & Konaklama --|
   |--> Aktivite & Rota -----|--> Bütçe Denetçisi --> Plan
              ^                         |
              +------- itiraz ----------+   (en fazla 2 tur)
```

**Neden multi-agent:** her ajanın kendi görevi, aracı ve kararı var; ikisi paralel çalışıyor; denetçi sonucu reddedip geri gönderebiliyor.

**Temel kural:** LLM fiyat, saat ve adres yazmaz. Araç çıktısındaki kaydın `id` değerini seçer; sayıları kod kopyalar.

## Kurulum

```
python -m pip install -r requirements.txt
python -m backend.graph     # sahte veriyle uçtan uca demo
python -m pytest            # testler
```

İskelet **sahte veriyle** çalışır ve LLM çağırmaz. Herkes kendi dosyasındaki `TODO` kısmını gerçeğiyle değiştirir.

LLM ve API için `.env.example` dosyasını `.env` olarak kopyalayın. Kod `.env` dosyasını henüz kendisi okumuyor (Hasan ekleyecek); o zamana kadar değişkenleri terminalde tanımlayın.

## Kapsam (ilk sürüm)

- Kalkış: İstanbul, Ankara
- Varış: Roma, Barselona, Belgrad, Saraybosna, Budapeşte, Tiflis
- 2-7 gece, ekonomi uçuş, rezervasyon yok

## Veri kaynakları (kontrol: 12 Aralık 2026)

| Veri | Kaynak | Durum |
|---|---|---|
| Uçuş, otel | SerpApi | Ücretsiz planda ayda 250 arama; her cevabı kaydet |
| Hava | Open-Meteo | Denendi, anahtarsız. Tahmin yalnızca yakın günler için |
| Kur | Frankfurter | Denendi |
| Şehir rehberi | Wikivoyage | Denendi |
| Mekanlar | OpenStreetMap Overpass | Denemede 502 verdi; önceden indir |
| Rota | OSRM demo (araba), OpenRouteService (yürüme) | OSRM denendi; ORS anahtar ister, denenmedi |

Amadeus Self-Service kapandı, Duffel test modu gerçekçi fiyat vermiyor; ikisini de kullanmıyoruz.

## Birlikte çalışma kuralları

1. Herkes kendi dalında: `hasan-core`, `yigithan-travel`, `mehmetakif-activity`, `fatmanur-budget-ui`.
2. `main`'e yalnızca pull request ile; önce `python -m pytest` geçmeli.
3. `backend/contracts.py` ortak sözleşmedir; değişiklik ekibe sorulur.
4. Başkasının dosyasını değiştirme, sahibine söyle.
5. `.env` asla git'e girmez.
6. Testler sahte veriye bağlı. Ajanın gerçek API'ye geçince testte `MODE=mock` yolu çalışmaya devam etmeli.

## Sıra

1. Hasan iskeleti `main`'e koyar, herkes çeker.
2. Herkes kendi parçasını paralel yazar.
3. İlk birleşme: her şey `MODE=mock` ile çalışır.
4. `MODE=live`: canlı API -> hata olursa önbellek -> o da yoksa snapshot.
5. Ölçüm, sunum.
