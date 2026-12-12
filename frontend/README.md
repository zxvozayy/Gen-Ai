# BütçeRota arayüzü

En kolayı: `frontend/baslat.bat` dosyasına çift tıkla. Elle açmak istersen iki terminal gerekir.

```
python -m backend.api        # proje kökünde, API: http://localhost:8000
```

```
cd frontend
npm install
npm run dev                  # arayüz: http://localhost:3000
```

API kapalıyken "Kayıtlı planı göster" düğmesi (gerçek bir çalıştırmanın kaydı) `lib/sample_result.json` (`data/sample_result.json` kopyası) ile ekranları açar.
API adresi farklıysa `NEXT_PUBLIC_API_URL` ile değiştirilir.
