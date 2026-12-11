# اجرای حساب کاربری راهنمای سلامت

فایل `hamghadam-preview.html` برای بازبینی رابط است. برای ایجاد حساب و حفظ نشست، نسخهٔ میزبانی و API باید از یک مبدأ سرو شوند. سرویس پایتون به کتابخانهٔ جانبی نیاز ندارد. Python 3.10 به بالا، SQLite 3.35 به بالا و پشتیبانی OpenSSL از scrypt لازم‌اند.

## اجرای محلی

از ریشهٔ بستهٔ تحویلی این فرمان را اجرا کنید و در مرورگر به http://127.0.0.1:8769/profile/ بروید.

```sh
python3 server/serve_accounts.py --site public_html --db local-data/accounts.sqlite3
```

از ریشهٔ سورس می‌توانید به‌جای `public_html` مسیر `work/account-hosting` را بدهید. مرورگر باید کوکی Secure را روی مبدأ loopback بپذیرد. سرور محلی درخواست فرم‌ها و اسکریپت‌های بیرونی را مسدود می‌کند تا بازبینی، داده‌ای به سرویس اصلی نفرستد. ورود و ثبت‌نام در این اجرا از SQLite واقعی با دادهٔ آزمایشی استفاده می‌کنند.

## ساخت از سورس

```sh
npm ci --ignore-scripts
python3 scripts/build_preview.py
python3 scripts/build_pages.py
python3 scripts/build_hosting.py --skip-prerender --output work/account-seed
node scripts/prerender.cjs work/account-seed
python3 scripts/build_hosting.py --output work/account-hosting
```

برای انتخاب Chromium نصب‌شده، `CHROMIUM_PATH` را تنظیم کنید. پوشه‌های خروجی ساخت باید خالی یا تازه باشند.

## نیازمندی هاست

- فایل‌های استاتیک در ریشهٔ سایت و `profile/index.html` به‌عنوان ورودی مسیر پروفایل سرو شوند. برای `/profile` و `/profile/` هدر `X-Robots-Tag: noindex, follow` و `Cache-Control: no-store` تنظیم شود.
- وب‌سرور HTTPS، مسیر `/api/auth/` را با حفظ مسیر کامل به یک سرور WSGI نظیر Gunicorn یا Passenger متصل کند. نقطهٔ ورود `server/wsgi.py` است. دایرکتوری کاری فرایند WSGI را روی `server/` بگذارید. سرویس API را فقط روی loopback یا سوکت داخلی در دسترس پروکسی قرار دهید.
- `RAHNAMA_ORIGIN=https://rahnamasalamat.ir` و `RAHNAMA_ACCOUNT_DB` را با مسیر مطلق و پایدار خارج از document root تنظیم کنید. پوشه و فایل SQLite فقط برای کاربر سرویس قابل دسترسی باشند. پشتیبان را با ابزار SQLite تهیه کنید تا داده‌های WAL هم پوشش داده شوند. خود دیتابیس، دادهٔ آزمایشی و فایل‌های جانبی آن جزو بستهٔ نصب نیستند.
- برای محدودیت درخواست، API از `REMOTE_ADDR` معتبر WSGI استفاده می‌کند. اگر پشت پراکسی اجرا می‌شود، آدرس واقعی را فقط از پراکسی مورد اعتماد بگیرید و هدرهای ارسالی کاربر را نپذیرید. ظرفیت CPU و حافظه را با هزینهٔ scrypt و تعداد workerها بسنجید. حداکثر دو محاسبهٔ هم‌زمان scrypt در هر فرایند مجاز است.
- تنظیمات WSGI، فضای پایدار SQLite، مسیرها و کوکی‌ها باید روی هاست واقعی آزموده شوند. سرور `serve_accounts.py` برای بازبینی محلی است.
