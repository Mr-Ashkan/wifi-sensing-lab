# آزمایش غیرپزشکی تنفس با ESP32 و Wi-Fi CSI

این پروژه برای یک فرد تقریباً بی‌حرکت، تغییرات دوره‌ای بسیار کوچک CSI را بررسی
و نرخ غالب را به‌صورت **آزمایشی** بر حسب تنفس در دقیقه گزارش می‌کند. تمام پردازش
روی ESP32 انجام می‌شود و دادهٔ خام CSI ذخیره یا به سرور ارسال نمی‌شود.

> **هشدار جدی:** این پروژه ابزار پزشکی، پایش بیمار، تشخیص قطع تنفس، هشدار خواب،
> تشخیص بیماری یا وسیلهٔ نجات جان نیست. نبود خروجی معتبر به معنی نبود تنفس نیست.
> برای هر تصمیم پزشکی فقط از تجهیزات تأییدشده و متخصص سلامت کمک بگیرید.

## سخت‌افزار

- یک ESP32 DevKit مبتنی بر ESP32 کلاسیک
- یک روتر ۲٫۴ گیگاهرتزی
- کابل USB داده‌دار
- یک کامپیوتر برای Flash و مشاهدهٔ Serial

ESP32 و روتر را ثابت، با فاصلهٔ حدود ۱ تا ۳ متر و در دو سمت محل نشستن فرد قرار
دهید. برای شروع، پنکه و حرکت پرده را حذف و فقط یک فرد در محیط نگه دارید.

## سریع‌ترین روش: فایل آمادهٔ Release

از صفحهٔ [Releases](https://github.com/Mr-Ashkan/wifi-sensing-lab/releases) فایل
`respiration-experiment-<version>.zip` را دانلود و Extract کنید. سپس:

```powershell
py -m pip install esptool pyserial
py -m esptool --chip esp32 --port COM5 write_flash 0x0 respiration-experiment-<version>-complete.bin
python configure_serial.py --port COM5
python monitor_serial.py --port COM5
```

به‌جای `COM5` پورت برد خودتان را بگذارید. فایل `complete.bin` شامل Bootloader،
جدول پارتیشن و برنامه است و برای Flash به کامپایل نیاز ندارد. بار اول، ابزار
`configure_serial.py` نام و رمز Wi-Fi را با ورودی مخفی رمز روی NVS برد ذخیره
می‌کند. برای عوض‌کردن شبکه:

```powershell
python configure_serial.py --port COM5 --clear
```

## ساخت از سورس

ESP-IDF 5.4 یا جدیدتر:

```powershell
cd projects\respiration-experiment\firmware
idf.py set-target esp32
idf.py menuconfig
idf.py build
idf.py -p COM5 flash monitor
```

نام و رمز Wi-Fi در `menuconfig` اختیاری است؛ اگر خالی بماند، Firmware در اولین
Boot آن‌ها را از Serial می‌پرسد.

## خروجی

هر پنج ثانیه یک خط JSON چاپ می‌شود:

```text
RESP,{"status":"valid","bpm":15.0,"confidence":0.82,"coverage":0.98,"motion":0.16,"samples":600,"packets":1180,"dropped":0}
```

حداقل ۳۰ ثانیه برای گرم‌شدن لازم است و پنجرهٔ پیش‌فرض ۶۰ ثانیه است. در صورت
حرکت زیاد، دادهٔ ناکافی یا سیگنال ضعیف به‌جای عدد، وضعیت مناسب گزارش می‌شود.

## تست الگوریتم روی کامپیوتر

```powershell
cd projects\respiration-experiment\analysis
python -m unittest -v
python demo.py
```

این تست‌ها فقط منطق پردازش را با سیگنال مصنوعی بررسی می‌کنند و دقت روی انسان را
اثبات نمی‌کنند. جزئیات در [سند الگوریتم](docs/ALGORITHM.md) آمده است.

## فرمان‌های Serial

```text
status       تعداد بسته‌ها و SSID را نشان می‌دهد
wifi-clear   اطلاعات Wi-Fi را پاک و برد را Restart می‌کند
help         راهنما را چاپ می‌کند
```

## منابع رسمی

- [راهنمای Wi-Fi CSI در ESP-IDF](https://docs.espressif.com/projects/esp-idf/en/latest/esp32/api-guides/wifi-driver/wifi-vendor-features.html)
- [مخزن رسمی ESP-CSI](https://github.com/espressif/esp-csi)

استفاده فقط با اطلاع و رضایت افراد حاضر در محیط مجاز است.
