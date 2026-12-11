# اجرای حساب کاربری راهنمای سلامت

حساب‌ها در تب `Users` ذخیره می‌شوند. API پایتون رمز را با Argon2id و salt تصادفی هش می‌کند. نشست و محدودیت تلاش در SQLite سمت سرور می‌مانند.

## اجرای محلی با دادهٔ آزمایشی

از ریشهٔ بستهٔ تحویلی این فرمان‌ها را اجرا کنید و به http://127.0.0.1:8769/profile/ بروید.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r server/requirements.txt
.venv/bin/python server/serve_accounts.py --site public_html \
  --db local-data/sessions.sqlite3 --test-sheet local-data/users-test.sqlite3
```

از ریشهٔ سورس می‌توانید برای `--site` مسیر خروجی ساخت را بدهید. `--test-sheet` رفتار تب Users را با جدولی جداگانه شبیه‌سازی می‌کند. ثبت‌نام و ورود از API واقعی محلی عبور می‌کنند. دادهٔ آزمایشی به Google Sheets ارسال نمی‌شود. پیش‌نمایش محلی سرویس‌های بیرونی فرم‌ها و ماتومو را مسدود می‌کند. برای اجرای API، Python 3.10 به بالا و SQLite 3.35 به بالا لازم است.

## مقصد Google Sheets

فایل فعلی از `CENTER_SPREADSHEET_ID` در `google-sheets/Code.gs` شناسایی شد. مقصد پیش‌فرض پل همان فایل «Rahnamaye Salamat feedback» است. فایل فعلی مجوز ویرایش عمومی با لینک دارد. دسترسی و تب‌های فعلی را برای این تغییر دست نزنید. برای اتصال حساب واقعی، مالک باید یک فایل خصوصی و محدود برای حساب‌ها تأیید کند، یا خصوصی شدن فایل فعلی را پس از بررسی اثر آن روی فرم‌های پروژه جداگانه تأیید کند. پل در صورت عمومی یا اشتراکی بودن فایل، یا نامشخص بودن سطح دسترسی، خواندن و نوشتن حساب را متوقف می‌کند.

در فایل مقصد تأییدشده، تب `Users` و این شش ستون را به همین ترتیب ایجاد کنید.

```text
user_id | name | phone_normalized | category | password_hash | created_at
```

پروژهٔ جداگانهٔ Apps Script را از `server/sheets-bridge/` به‌عنوان مالک فایل بسازید. خدمات پیشرفتهٔ Drive v3 و Sheets v4 را طبق manifest فعال کنید. این کد را در Apps Script فعلی فرم‌ها جایگزین نکنید. پل باید از یک پروژه و یک نسخهٔ فعال سرو شود تا `LockService.getScriptLock()` همهٔ نویسنده‌ها را پوشش دهد. نوشتن ردیف با `RAW` انجام می‌شود. حساب‌ها فقط از طریق همین پل اضافه شوند. هر نویسندهٔ دیگری می‌تواند قفل پروژه را دور بزند.

کلید مشترک را با یک تولیدکنندهٔ رمز امن بسازید. ۳۲ بایت تصادفی را به‌شکل ۶۴ نویسهٔ هگز در Script Property به نام `USERS_BRIDGE_KEY` و در Secret محیط پایتون به نام `RAHNAMA_USERS_BRIDGE_KEY` قرار دهید. شناسهٔ فایل مقصد را در Script Property `USERS_SPREADSHEET_ID` تنظیم کنید. وب‌اپ را با اجرای مالک منتشر کنید و حالت دسترسی را طوری تنظیم کنید که سرور پایتون بتواند درخواست HTTPS امضاشده را مستقیم به `/exec` بفرستد. نشانی `/exec` را در `RAHNAMA_USERS_BRIDGE_URL` قرار دهید. امضا پیش از هر دسترسی به شیت بررسی می‌شود. رمز خام هیچ‌وقت به پل ارسال نمی‌شود.

## پیش‌نیاز اتصال به دامنه

- خروجی استاتیک در ریشهٔ سایت سرو شود و `profile/index.html` در دسترس باشد. برای مسیر پروفایل `X-Robots-Tag: noindex, follow` و `Cache-Control: no-store` تنظیم شود.
- وب‌سرور HTTPS، مسیر کامل `/api/auth/` را به WSGI هدایت کند. نقطهٔ ورود `server/wsgi.py` است و دایرکتوری کاری WSGI باید `server/` باشد. سرویس WSGI فقط روی سوکت داخلی یا loopback اجرا شود.
- `RAHNAMA_ORIGIN=https://rahnamasalamat.ir`، `RAHNAMA_ACCOUNT_DB` با یک مسیر مطلق و پایدار خارج از document root، و دو متغیر پل را برای فرایند WSGI تنظیم کنید. همهٔ workerهای Python یک میزبان باید از فایل SQLite یکسان استفاده کنند. برای چند میزبان، نشست‌ها و محدودیت تلاش به ذخیره‌ساز مشترک سمت سرور نیاز دارند. قفل ثبت‌نام در Apps Script بین همهٔ نویسنده‌های همان پروژه مشترک است.
- محدودیت درخواست از `REMOTE_ADDR` معتبر استفاده می‌کند. پشت پراکسی، فقط آدرس استخراج‌شده از پراکسی مورد اعتماد را به برنامه بدهید. پیش از فعال کردن حساب واقعی، رفتار کوکی، دسترسی به فایل خصوصی، تنظیم مسیر و بازیابی نشست را در محیط میزبانی بررسی کنید.
- موفقیت ثبت‌نام فقط پس از ثبت ردیف و ایجاد نشست اعلام می‌شود. در قطع ارتباط پس از ثبت ردیف، ورود با همان رمز حساب را بازیابی می‌کند. ثبت‌نام دوباره ردیف اضافه یا اطلاعات را بازنویسی نمی‌کند.

## ساخت و آزمون از سورس

```sh
npm ci --ignore-scripts
python3 scripts/build_preview.py
python3 scripts/build_pages.py
python3 scripts/build_hosting.py --output work/sheets-account-hosting
.venv/bin/python -m unittest discover -s tests -p 'test_account_api.py'
node tests/test_users_sheet_bridge.cjs
```

خروجی HTML رابط قبلی را حفظ می‌کند. اگر سورس رابط تغییر کرده و خروجی پیش‌رندر قدیمی است، ابتدا `python3 scripts/build_hosting.py --skip-prerender --output work/account-seed` و سپس `node scripts/prerender.cjs work/account-seed` را اجرا کنید.
