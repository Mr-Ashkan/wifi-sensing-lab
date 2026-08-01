# طبقه‌بندی حرکت با ESP32، Wi-Fi CSI و TinyML

این پروژه چهار وضعیت را مستقیماً روی ESP32 طبقه‌بندی می‌کند:

- `still`: محیط یا فرد تقریباً بی‌حرکت
- `walking`: راه‌رفتن
- `sitting`: **حرکت نشستن یا بلندشدن** در پنجرهٔ نمونه‌برداری
- `intense`: حرکت شدید مانند دویدن کوتاه یا تکان‌های بزرگ

ESP32 به روتر ۲٫۴ گیگاهرتزی متصل می‌شود، ویژگی‌های CSI را با کامپوننت رسمی
`esp_wifi_sensing` دریافت می‌کند، از هر پنجره ده ویژگی آماری می‌سازد و آن‌ها
را به یک شبکهٔ عصبی کوچک `10 → 12 → 4` می‌دهد. استنتاج کاملاً محلی و بدون
دوربین، میکروفون یا اتصال ابری انجام می‌شود.

## نکتهٔ بسیار مهم دربارهٔ مدل

فایل `firmware/main/model_data.h` یک **مدل نمونه ساخته‌شده با دادهٔ مصنوعی**
است و فقط سالم‌بودن Firmware و مسیر TinyML را ثابت می‌کند. شکل اتاق، روتر،
فاصله، آنتن و چیدمان روی CSI اثر زیادی دارند؛ برای خروجی واقعی باید با دادهٔ
همان اتاق مدل را دوباره آموزش دهید.

## ساختار

```text
motion-tinyml/
├── firmware/
│   ├── main/
│   │   ├── app_main.c
│   │   ├── feature_window.c/.h
│   │   ├── tinyml_inference.c/.h
│   │   └── model_data.h
│   └── sdkconfig.defaults
└── training/
    ├── capture_serial.py
    ├── generate_demo_data.py
    ├── train_model.py
    └── test_training.py
```

## ۱. ساخت و فلش Firmware

ESP-IDF نسخهٔ 5.4 یا جدیدتر لازم است:

```powershell
cd projects\motion-tinyml\firmware
idf.py set-target esp32
idf.py menuconfig
```

در منوی **WiFi Sensing Motion TinyML** نام و رمز وای‌فای ۲٫۴ گیگاهرتزی و
GPIO مربوط به LED را تنظیم کنید. سپس:

```powershell
idf.py build
idf.py -p COM5 flash monitor
```

پس از اتصال، ۱۵ ثانیه فرصت دارید اتاق را ترک کنید و کالیبراسیون ۳۰ ثانیه‌ای
آغاز می‌شود. بعد از پیام `TinyML monitoring started`، هر پنجره خروجی شبیه
زیر دارد:

```text
MLPRED,walking,0.873
```

## ۲. نصب ابزارهای آموزش

در یک PowerShell معمولی:

```powershell
cd projects\motion-tinyml\training
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

در زمان جمع‌آوری داده `idf.py monitor` را ببندید تا پورت سریال آزاد باشد.

## ۳. جمع‌آوری دادهٔ واقعی

برای هر کلاس حداقل ۲ تا ۵ دقیقه داده بگیرید:

```powershell
python capture_serial.py --port COM5 --label still   --seconds 180 --output data\my_room.csv
python capture_serial.py --port COM5 --label walking --seconds 180 --output data\my_room.csv
python capture_serial.py --port COM5 --label sitting --seconds 180 --output data\my_room.csv
python capture_serial.py --port COM5 --label intense --seconds 180 --output data\my_room.csv
```

هنگام کلاس `sitting` چندبار با مکث کوتاه بنشینید و بلند شوید؛ فردی که از قبل
بی‌حرکت روی صندلی نشسته در این تعریف کلاس `still` است. برای `intense` حرکت
بزرگ اما ایمن و تکرارپذیر انجام دهید.

اسکریپت فرمان برچسب را برای ESP32 می‌فرستد و خطوط `MLDATA` را در CSV ذخیره
می‌کند. فایل‌های CSV به‌طور پیش‌فرض توسط Git نادیده گرفته می‌شوند تا دادهٔ
حضور افراد ناخواسته منتشر نشود.

## ۴. آموزش و خروجی مدل C

```powershell
python train_model.py data\my_room.csv --output ..\firmware\main\model_data.h --epochs 1500
```

اسکریپت:

1. داده را به‌صورت Stratified به Train/Validation تقسیم می‌کند.
2. ویژگی‌ها را Standardize می‌کند.
3. شبکهٔ کوچک MLP را با Adam آموزش می‌دهد.
4. Accuracy و Confusion Matrix را چاپ می‌کند.
5. میانگین‌ها، Scaleها و وزن‌ها را به `model_data.h` صادر می‌کند.

پس از آموزش دوباره Firmware را Build و Flash کنید.

## فرمان‌های سریال Firmware

```text
help
label still
label walking
label sitting
label intense
label off
status
```

## تنظیم کیفیت

- ESP32 و روتر را ثابت و در دو سمت محل حرکت بگذارید.
- برای هر کلاس، افراد و سرعت‌های مختلف را در دادهٔ آموزش بگنجانید.
- بخشی از داده را در روز یا چیدمان دیگری بگیرید تا مدل بیش‌برازش نکند.
- اگر Confidence پایین است، تعداد نمونه‌ها را بیشتر کنید.
- پس از جابه‌جایی روتر یا ESP32، دوباره داده جمع‌آوری و مدل را آموزش دهید.

## محدودیت‌ها

- این مدل تعداد یا هویت افراد را تشخیص نمی‌دهد.
- `sitting` رویداد نشستن/بلندشدن است، نه حضور یک فرد نشسته.
- حیوان خانگی، پنکه، پرده و حرکت پشت دیوار می‌تواند کلاس را تغییر دهد.
- این پروژه سامانهٔ امنیتی، پزشکی یا تشخیص سقوط تأییدشده نیست.
- از طبقه‌بندی حضور فقط با اطلاع و رضایت افراد محیط استفاده کنید.

## منابع رسمی

- [Espressif ESP-CSI](https://github.com/espressif/esp-csi)
- [esp_wifi_sensing](https://components.espressif.com/components/espressif/esp_wifi_sensing)
