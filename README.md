# BudgetRoute: Multi-Agent Seyahat Araştırma Asistanı

Kullanıcı ne istediğini yazar; **altı ajan** birlikte uçuş, otel ve gezilecek yerleri araştırır, birbirini denetler ve her fiyatın kaynağı görünen bir öneri çıkarır.

> "Ankara'dan 11 Ocak'ta 4 gece Roma, 60 bin TL, müze ve yemek."
> Sonra: "bütçe 80 bin olsun", "müze yerine doğa", "bir gece daha ekle".

Arayüz ve ajan mesajları **İngilizce**. İstek İngilizce ya da Türkçe (Türkçe karaktersiz de) yazılabilir:

> "From Ankara on 11 January, 4 nights in Rome, 60,000 TL, museums and food."

## Ajanlar

| Ajan | Ne yapar | Sorumlu |
|---|---|---|
| Tercih Analisti | Cümleyi yapılandırılmış isteğe çevirir, eksik varsa sorar | Hasan |
| Ulaşım & Konaklama | Uçuş ve oteli bütçeye göre seçer | Yiğithan |
| Aktivite & Rota | Mekanları seçip günlere dağıtır, otel uzaksa itiraz eder, yolları (yürüme, otobüs/metro, araba süresi) çıkarır | Mehmet Akif |
| Bütçe Denetçisi | Toplamı hesaplar, aşımda geri gönderir | Fatmanur |
| Doğrulama | Uçuş fiyatını satıcıda kontrol eder | Hasan |
| Öneri | Herkesi dinleyip son kararı yazar | Hasan |

Orkestratör ve API: Hasan, Yiğithan. Arayüz: Fatmanur.

```mermaid
flowchart LR
    U[Kullanıcı] --> P[Tercih] --> T[Ulaşım] --> A[Aktivite] --> B[Bütçe] --> V[Doğrulama] --> O[Öneri]
    A -. "otel uzak" .-> T
    B -. "pahalı" .-> T
```

**Temel kural:** LLM fiyat, saat ve adres yazmaz; araç çıktısındaki kaydın `id` değerini seçer, rakamı kod kopyalar.

Dosyaların tek tek açıklaması ve sunum soruları: **[docs/MIMARI.md](docs/MIMARI.md)**

## Çalıştırma

```
python -m pip install -r requirements.txt
```

`.env.example` dosyasını `.env` olarak kopyalayıp anahtarları yazın (`.env` git'e girmez):

| Değişken | Nereden | Olmazsa |
|---|---|---|
| `LLM_API_KEY` | aistudio.google.com → Get API key (ücretsiz) | Ajanlar metni anlayamaz |
| `SERPAPI_KEY` | serpapi.com (ücretsiz, ayda 250 arama) | Kayıtlı uçuş/otel verisi kullanılır, akışta yazar |
| `SERPAPI_KEY_2` … `_10` | isteğe bağlı | İlk hesabın arama hakkı bitince sırayla denenir |

Sonra `baslat.bat` dosyasına çift tıklayın (arayüz: http://localhost:3000). Arayüzsüz denemek için:

```
python -m backend.graph "Ankara'dan 11 Ocak'ta 4 gece Roma, 60 bin TL, müze ve yemek"
```

## Test ve denetim

```
python -m pytest             # ajan mantığı, internetsiz
python -m eval.user_agent    # canlı denetim: sistemi kullanıcı gibi dener (kota harcar)
python -m eval.run           # ölçüm: sistemimiz ile araçsız tek LLM karşılaştırması
```

## Veri kaynakları

| Veri | Kaynak |
|---|---|
| Uçuş, otel | SerpApi (Google Flights / Hotels); yedek: `data/offers/` |
| Mekanlar | OpenStreetMap (ODbL), Wikidata, Wikivoyage: `data/places/` (İngilizce adlar: `python -m scripts.english_names`) |
| Yol tarifi | FOSSGIS yaya rotası; otobüs/metro ve araba: SerpApi (Google Maps) |
| Hava | Open-Meteo (yalnızca 16 gün içindeki tarihler) |
| Döviz | Frankfurter |
| Günlük harcama | Numbeo: `data/daily_costs.json`; diğer şehirlerde Dünya Bankası fiyat düzeyinden tahmin |
| Havalimanları | OurAirports: `data/cities.json` (`python -m scripts.build_cities`) |

## Kapsam ve sınırlar

- Kalkış Türkiye'nin 81 ili ve ilçeleri (`data/origins.json`, `python -m scripts.build_origins`); 2-7 gece.
- Varış: `data/cities.json` içindeki 291 şehir; listede olmayan yer ilk sorulduğunda haritadan eklenir (mekan indirmek birkaç dakika sürebilir).
- Yakın yurt içi geziler (400 km altı) karayoluyla planlanır. Havalimanı uzaksa oraya gidiş plana ayrı bir adım olarak eklenir.
- Otobüs/araç ücreti bütçeye dahil değildir (ücretsiz ve gerçek bir fiyat kaynağı yok); bilet araması için link verilir.
- Roma, Barselona, Belgrad, Saraybosna, Budapeşte, Tiflis: günlük harcama Numbeo verisi, kayıtlı uçuş/otel yedeği var. Diğer şehirlerde günlük harcama ülke fiyat düzeyinden tahmindir ve uçuş/otel için canlı arama gerekir.
- Rezervasyon yapmaz, plan ve kaynak linki verir.
- Günlük harcama tahmindir; müze bileti, havalimanı ulaşımı ve bagaj dahil değildir.
- Toplu taşıma yalnızca uzun yürüyüşlerde aranır ve gündüz seferlerine göredir.
- Restoran puanı ve güncel açıklık durumu doğrulanmaz.

## Ekip çalışma kuralları

Claude ile çalışanlar için talimat: [CLAUDE.md](CLAUDE.md). Görev dosyaları: [docs/gorevler/](docs/gorevler/).
