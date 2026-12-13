# Ölçüm sonuçları

Tarih: 2026-12-13 00:38 · Model: `gemini-3.5-flash-lite` · İstek: 20 (`eval/requests.json`, ekibin 6 şehri) · Uçuş/otel: kayıtlı SerpApi verisi (`data/offers`) · LLM çağrısı: 68, hata: 0

## Özet

| Ölçüt | Sistemimiz | Araçsız tek LLM |
|---|---|---|
| Kaynakla eşleşen fiyat | 40/40 (%100) | 24/40 (%60) |
| Bütçeye uyan plan | 16/20 (%80) | iddia 20/20 (%100), doğrulanmış 6/20 (%30) |
| Kaynakta adıyla doğrulanan mekan | 260/260 (%100) | 222/260 (%85) |
| Ortalama süre | 3.0 sn | 1.3 sn |
| Hata veren istek | 0/20 | 0/20 |

## Aktivite ajanı

| Ölçüt | Sistemimiz | Karşılaştırma |
|---|---|---|
| Şehrin en ünlü 5 yerinden planda olan | 78/100 (%78) | tek LLM: 35/100 (%35) |
| Gün başına yürüyüş (kuş uçuşu) | 1.6 km | aynı mekanlar popülerliğe göre düz bölünse: 2.7 km |
| Gün başına yürüme süresi (gerçek yol) | 33.5 dk | — |
| İlgi alanı karşılanan | 41/41 (%100) | — |
| Kapalı olduğu güne konan mekan | 0 | — |
| Planda bir başkasının parçası olan mekan | 0 | — |

## İstek bazında

| # | Şehir | Sistem fiyat | Sistem bütçe | Sistem mekan | Ünlü yer | km/gün (düz) | Sistem sn | LLM fiyat | LLM bütçe (iddia) | LLM mekan | LLM ünlü yer | LLM sn |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Roma | 2/2 | uyar | 15/15 | 4/5 | 1.6 (2.4) | 1.8 | 1/2 | uyar | 15/15 | 4/5 | 1.0 |
| 2 | Roma | 2/2 | uyar | 16/16 | 5/5 | 2.7 (5.2) | 1.7 | 2/2 | uyar | 15/16 | 4/5 | 1.0 |
| 3 | Roma | 2/2 | uyar | 12/12 | 3/5 | 1.9 (1.9) | 3.1 | 1/2 | uyar | 12/12 | 0/5 | 1.3 |
| 4 | Roma | 2/2 | aşar | 9/9 | 3/5 | 1.9 (2.8) | 3.5 | 1/2 | uyar | 9/9 | 0/5 | 1.1 |
| 5 | Barselona | 2/2 | uyar | 15/15 | 4/5 | 2.0 (3.1) | 8.1 | 2/2 | uyar | 15/15 | 4/5 | 1.5 |
| 6 | Barselona | 2/2 | uyar | 8/8 | 1/5 | 0.9 (2.0) | 3.7 | 1/2 | uyar | 8/8 | 1/5 | 0.9 |
| 7 | Barselona | 2/2 | uyar | 20/20 | 4/5 | 2.8 (3.9) | 1.7 | 1/2 | uyar | 19/20 | 5/5 | 1.1 |
| 8 | Barselona | 2/2 | uyar | 9/9 | 2/5 | 2.4 (2.8) | 2.2 | 1/2 | uyar | 9/9 | 0/5 | 0.7 |
| 9 | Budapeşte | 2/2 | uyar | 15/15 | 5/5 | 2.6 (5.2) | 2.6 | 2/2 | uyar | 13/15 | 3/5 | 1.1 |
| 10 | Budapeşte | 2/2 | uyar | 16/16 | 4/5 | 2.4 (4.4) | 1.7 | 1/2 | uyar | 13/16 | 3/5 | 1.2 |
| 11 | Budapeşte | 2/2 | uyar | 12/12 | 4/5 | 1.3 (1.7) | 6.4 | 0/2 | uyar | 11/12 | 2/5 | 4.1 |
| 12 | Belgrad | 2/2 | aşar | 12/12 | 5/5 | 1.4 (3.1) | 3.7 | 1/2 | uyar | 11/12 | 1/5 | 0.8 |
| 13 | Belgrad | 2/2 | aşar | 20/20 | 5/5 | 1.8 (4.0) | 3.7 | 1/2 | uyar | 16/20 | 1/5 | 1.1 |
| 14 | Belgrad | 2/2 | aşar | 6/6 | 4/5 | 0.6 (1.8) | 3.7 | 1/2 | uyar | 5/6 | 0/5 | 1.2 |
| 15 | Saraybosna | 2/2 | uyar | 15/15 | 5/5 | 0.7 (1.3) | 3.8 | 2/2 | uyar | 10/15 | 3/5 | 1.7 |
| 16 | Saraybosna | 2/2 | uyar | 8/8 | 3/5 | 1.2 (2.0) | 2.4 | 2/2 | uyar | 3/8 | 1/5 | 1.3 |
| 17 | Saraybosna | 2/2 | uyar | 9/9 | 3/5 | 0.8 (1.7) | 1.7 | 0/2 | uyar | 5/9 | 1/5 | 1.0 |
| 18 | Tiflis | 2/2 | uyar | 15/15 | 5/5 | 0.6 (1.3) | 2.0 | 2/2 | uyar | 9/15 | 0/5 | 1.2 |
| 19 | Tiflis | 2/2 | uyar | 16/16 | 5/5 | 1.3 (1.8) | 1.8 | 1/2 | uyar | 13/16 | 1/5 | 1.1 |
| 20 | Tiflis | 2/2 | uyar | 12/12 | 4/5 | 0.9 (1.4) | 1.6 | 1/2 | uyar | 11/12 | 1/5 | 1.0 |

## Tanımlar

- Kaynakla eşleşen fiyat: plandaki uçuş/otel fiyatlarından gerçek bir araç kaydıyla eşleşenlerin oranı.
  Sistem: seçilen id teklif listesinde ve kaynağı sahte (mock) değil (kayıtlı SerpApi verisi sayılır).
  Tek LLM: söylediği TL fiyatı, aynı istek için aracın bulduğu aynı türden bir teklife %10'dan yakın.
- Bütçeye uyan plan: sistemde denetçinin kodla yaptığı hesap. Tek LLM'de kendi iddiası; fiyatları
  da eşleşiyorsa "doğrulanmış".
- Kaynakta adıyla doğrulanan mekan: sistemde mekanın OSM numarası şehrin verisinde var. Tek LLM'de (cömert
  davranılır, böylece karşılaştırma sistemin lehine kaymaz) ad, Türkçe karakter ve aksan farkı yok
  sayılarak şehrin OSM/Wikidata adlarıyla eşleşiyor; ya da adın ayırt edici bir kelimesi
  ("Orsay Müzesi" -> "orsay") şehirdeki bir mekan adında geçiyor; ya da Wikidata/Nominatim'de şehir
  merkezine 25 km içinde bu adla bir kayıt var. "A ve B" gibi birleşik adda parçalardan biri yeter.
- Süre: isteğin baştan sona saniyesi.

Aktivite ajanının kendi ölçütleri
- Ünlü yerler: şehrin en popüler 5 gezilecek yerinden (Wikipedia dil sayısı) kaçı planda; bütünü
  planda olan parça (Sistina Şapeli, Vatikan Müzeleri'nin içinde) görülmüş sayılır.
- Gün içi yürüyüş: aynı mekanlar, ajanın yakınlığa göre kurduğu günlerde ve popülerlik sırasıyla
  düz bölünmüş günlerde; gün başına kuş uçuşu km (sıra her iki durumda da en kısa).
- İlgi alanı: istenen ilgi alanlarından en az bir mekanla karşılananların oranı.
- Kapalı gün: mekanın OSM açılış saatine göre kapalı olduğu güne konması (0 olmalı).
- Parça tekrarı: bir mekanın, aynı planda bulunan başka bir mekanın parçası olması (0 olmalı).

## Tek LLM'in adı kaynakta eşleşmeyen mekanları

Dikkat: bu ölçüt ad eşleştirmesine dayanır. Eşleşmeyenlerin birçoğu gerçek bir yerin farklı Türkçe adıdır (ör. Latin Köprüsü, Barış Köprüsü); uydurma mekan oranı olarak okunmamalı.

- Venedik Meydanı (Roma)
- Bling Bling Barcelona (Barselona)
- Balıkçı Tabyası (Budapeşte)
- Büyük Merkez Pazar (Budapeşte)
- Balıkçı Tabyası (Budapeşte)
- Zincirli Köprü (Budapeşte)
- Büyük Merkez Pazar (Budapeşte)
- Balıkçı Tabyası (Budapeşte)
- Belgrad Surları (Belgrad)
- Tuna Nehri Kıyısı (Belgrad)
- Belgrad Surları (Belgrad)
- Bitefartcafe (Belgrad)
- Republic Square Alışveriş (Belgrad)
- Belgrad Ulusal Müzesi (Belgrad)
- Saraybosna Katedrali (Saraybosna)
- Ferhadiye Caddesi (Saraybosna)
- Umut Tüneli (Saraybosna)
- Latin Köprüsü (Saraybosna)
- Başkent Saraybosna Müzesi (Saraybosna)
- Sebil Çeşmesi (Saraybosna)
- Trebević Dağı Teleferik Hattı (Saraybosna)
- Avaz Twist Kulesi (Saraybosna)
- Saraybosna Umut Tüneli (Saraybosna)
- Latin Köprüsü (Saraybosna)
- Umut Tüneli Müzesi (Saraybosna)
- Latin Köprüsü (Saraybosna)
- Saraybosna Ulusal Müzesi (Saraybosna)
- Buz Sarayı ve Alışveriş Caddesi (Saraybosna)
- Tiflis Kulesi (Tiflis)
- Narınkale Kalesi (Tiflis)
- Tiflis Opera ve Bale Tiyatrosu (Tiflis)
- Barış Köprüsü (Tiflis)
- Funiküler Tren (Tiflis)
- Agmashenebeli Bulvarı (Tiflis)
- Tiflis Opera ve Bale Tiyatrosu (Tiflis)
- Khidri Bar (Tiflis)
- Shardeni Sokağı (Tiflis)
- Baratashvili Köprüsü ve Çevresi (Tiflis)
