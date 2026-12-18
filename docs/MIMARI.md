# Mimari ve sunum rehberi

Bu dosya projeyi anlatacak kişi için: hangi dosya ne yapıyor, bir istek sistemde nasıl ilerliyor, hocadan gelebilecek sorular.

## Klasörler

```
backend/                 Sunucu ve ajanlar (Python)
├── agents/              Her dosya bir ajan
│   ├── preference.py    1. Tercih Analisti    cümleyi yapılandırılmış isteğe çevirir
│   ├── travel.py        2. Ulaşım & Konaklama uçuş ve oteli seçer
│   ├── activity.py      3. Aktivite & Rota    mekanları seçip günlere dağıtır
│   ├── budget.py        4. Bütçe Denetçisi    toplamı hesaplar, aşımda geri gönderir
│   ├── verifier.py      5. Doğrulama          fiyatı satıcıda kontrol eder
│   └── advisor.py       6. Öneri              herkesi dinleyip son kararı yazar
├── tools/               Ajanların kullandığı araçlar (dış servisler)
│   ├── serpapi.py       uçuş ve otel araması
│   ├── cache.py         aynı aramayı tekrar yapmamak için
│   ├── osm.py           gezilecek yer verisi (OpenStreetMap)
│   ├── places_filter.py ham harita kayıtlarını süzen kurallar
│   ├── route.py         gezme sırası ve yürüme süresi (OpenStreetMap yaya rotası)
│   ├── hours.py         mekanın kapalı olduğu günler
│   ├── directions.py    otobüs/metro hattı ve araba süresi (Google Maps, SerpApi)
│   ├── weather.py       yağmur tahmini
│   └── wikivoyage.py    şehir özeti
├── graph.py             Orkestratör: ajanları bağlar, mesajları taşır
├── contracts.py         Ajanların ortak veri tipleri
├── cities.py            planlanabilen şehirler: havalimanı, merkez, günlük harcama
├── llm.py               Yapay zekâ modeline istek (kota dolarsa yedek model)
├── text.py              Türkçe metin karşılaştırma
└── api.py               Arayüzün bağlandığı HTTP sunucusu
frontend/                Arayüz (Next.js)
├── app/page.tsx         tek sayfa
├── components/          ekran parçaları (konuşma, bütçe çubuğu, kartlar, harita)
└── lib/                 sunucuyla iletişim ve tipler
data/
├── places/              şehirlerin gerçek mekanları
├── offers/              kayıtlı uçuş/otel (canlı arama olmazsa yedek)
├── daily_costs.json     şehir başına günlük harcama (kaynaklı)
└── test_data/           yalnızca testlerin kullandığı örnek veri
tests/                   otomatik testler (internete çıkmaz)
eval/                    canlı denetim ve ölçüm
scripts/                 veri indirme betikleri (bir kez çalıştırılır)
docs/                    bu rehber ve görev dağılımı
baslat.bat               çift tıkla: sunucu + arayüz
```

## Bir istek nasıl ilerliyor

Örnek: *"Ankara'dan 11 Ocak'ta 4 gece Roma, 60 bin TL, müze ve yemek"*

```mermaid
flowchart LR
    U[Kullanıcı] --> P[Tercih Analisti]
    P --> T[Ulaşım & Konaklama]
    T --> A[Aktivite & Rota]
    A --> B[Bütçe Denetçisi]
    B --> V[Doğrulama]
    V --> O[Öneri]
    A -. "otel uzak" .-> T
    B -. "pahalı" .-> T
```

1. **Tercih Analisti** cümleden kalkış, şehir, tarih, gece, bütçe ve ilgi alanlarını çıkarır. Eksik varsa sorar.
2. **Ulaşım & Konaklama** SerpApi'den teklifleri alır, mantıksız olanları eler, bütçeye göre birer uçuş ve otel seçer.
3. **Aktivite & Rota** ilgi alanına göre gerçek mekanları seçer, yakın olanları aynı güne koyar. Otel uzaksa itiraz eder.
4. **Bütçe Denetçisi** toplamı hesaplar. Aşıyorsa Ulaşım ajanından daha ucuzunu ister (en fazla iki kez).
5. **Doğrulama** seçilen uçuşun satıcıdaki fiyatına bakar.
6. **Öneri** hepsinin sonucunu ve konuşmasını okuyup kararı yazar.

## Hocanın sorabilecekleri

**Bu neden multi-agent, tek bir LLM değil mi?**
Her ajanın kendi görevi, kendi veri kaynağı ve kendi kararı var. Birbirine adresli mesaj gönderiyorlar ve birbirlerinin kararına itiraz edebiliyorlar (`backend/graph.py`).

**Halüsinasyonu nasıl önlediniz?**
- LLM fiyat, saat, adres üretmiyor; yalnızca listedeki kaydın `id` değerini seçiyor, rakamı kod kopyalıyor.
- Listede olmayan `id` reddediliyor.
- Tercih Analisti her kritik bilgi için mesajdan birebir alıntı vermek zorunda (`preference.py`).
- "Direkt uçuş" ve "merkezi otel" gibi iddialar kodda veriyle karşılaştırılıyor.
- Bütçe hesabı tamamen kodda.

**Model cevap vermezse ne oluyor?**
Yedek modele geçiliyor; o da olmazsa her ajanın kurala dayalı bir yedek seçimi var ve bu ajan akışında yazıyor.

**Nasıl test ettiniz?**
`python -m pytest`: ajanların mantığı, internetsiz. `python -m eval.user_agent`: sistemi kullanıcı gibi canlı deneyen denetim; bir şeyi değiştirip cevabın da değiştiğine bakıyor.

**Sınırları neler?** (açıkça söyleyin)
- Türkiye'nin her il/ilçesinden çıkış, 2-7 gece. 291 hazır varış (`data/cities.json`), listede olmayan yer haritadan eklenir. Karayolu ücreti bütçeye dahil değil; 6 şehir dışında günlük harcama ülke fiyat düzeyinden tahmin, yedek uçuş/otel verisi yok.
- Günlük harcama tahmin; müze bileti, havalimanı ulaşımı ve bagaj dahil değil. Yürüme süresi yaya yolundan; rota servisi cevap vermezse kuş uçuşu tahmin. Toplu taşıma yalnızca uzun yürüyüşlerde aranır (kota) ve gündüz seferlerine göredir. Hava tahmini yalnızca 16 gün öncesinden var. Geçici kapalı yerler haritada görünmeyebilir; bilinenler `data/closed_places.json` içinde.

**Rotayı kim buluyor?**
Aktivite & Rota ajanı: yürüme süresini yaya rotası servisinden alıyor, uzun yollarda otobüs/metro arıyor ve hangisiyle gidileceğine kendi karar veriyor. Google Maps linki yalnızca kontrol için.
- Otel fiyatı ikinci kez doğrulanmıyor.
- Ücretsiz servis kotaları: SerpApi ayda 250 arama, Gemini dakikalık sınır.
