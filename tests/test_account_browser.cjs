const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const { chromium } = require('playwright');

const base = process.env.ACCOUNT_TEST_URL || 'http://127.0.0.1:8769';
const passphrase = '  این فقط عبارت آزمایشی حساب است  ';
const accounts = [
  { name: 'نام آزمایشی پرستار', phone: '+۹۸ ۹۱۳-۱۲۳ ۴۵۶۷', normalized: '09131234567', category: 'nurse', label: 'پرستار' },
  { name: 'نام آزمایشی داروخانه', phone: '٠٠٩٨٥١٣٢١٢٣٤٥٦', normalized: '05132123456', category: 'pharmacy', label: 'داروخانه' },
  { name: 'نام آزمایشی بیمارستان', phone: '۰۵۱-۳۲۱۲۳۴۵۷', normalized: '05132123457', category: 'hospital', label: 'بیمارستان' },
  { name: 'نام آزمایشی مرکز', phone: '0098 915-1234567', normalized: '09151234567', category: 'service_center', label: 'مرکز خدماتی' }
];

async function guest(page) {
  await page.getByRole('heading', { name: 'ورود', exact: true }).waitFor();
}

async function profile(page, account) {
  await page.locator('.account-details').waitFor();
  assert.deepEqual(await page.locator('.account-details dd').allTextContents(),
    [account.name, account.normalized, account.label]);
  assert.equal(await page.evaluate(() => [...Object.values(localStorage), ...Object.values(sessionStorage)]
    .some(value => value.includes('نام آزمایشی') || value.includes('عبارت آزمایشی حساب'))), false);
}

async function register(page, account) {
  await page.getByRole('button', { name: 'حساب نداری؟ ثبت‌نام' }).click();
  await page.getByLabel('نام', { exact: true }).fill('  '+account.name+'  ');
  await page.getByLabel('شماره تماس').fill(account.phone);
  await page.getByLabel('دسته‌بندی').selectOption(account.category);
  await page.getByLabel('رمز عبور', { exact: true }).fill(passphrase);
}

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH || '/usr/bin/chromium', args: ['--no-sandbox']
  });
  try {
    const openContexts = [];
    for (let i = 0; i < accounts.length; i++) {
      const account = accounts[i];
      const width = i % 2 === 0 ? 320 : 1440;
      const context = await browser.newContext({ viewport: { width, height: 760 } });
      openContexts.push(context);
      const page = await context.newPage();
      const errors = [];
      page.on('pageerror', error => errors.push(error.message));
      await context.route('**/*', route => route.request().url().startsWith(base+'/') ? route.continue() : route.abort());
      const response = await page.goto(base + (i % 2 === 0 ? '/profile' : '/profile/'));
      assert.equal(response.status(), 200);
      await guest(page);
      assert.equal(await page.title(), 'پروفایل | راهنمای سلامت');
      assert.match(await page.locator('meta[name=robots]').getAttribute('content'), /noindex/);
      const nav = page.getByRole('navigation', { name: 'ناوبری اصلی' });
      assert.deepEqual(await nav.getByRole('link').allTextContents(), ['خانه', 'بازخورد', 'معرفی مرکز', 'درباره ما', 'پروفایل']);
      assert.equal(await nav.getByRole('link', { name: 'پروفایل' }).getAttribute('aria-current'), 'page');
      await nav.getByRole('link', { name: 'پروفایل' }).locator('svg').waitFor();
      if (i === 0) {
        await page.getByRole('button', { name: 'ورود', exact: true }).click();
        await page.locator('#account-phone-error').waitFor();
        assert.equal(await page.evaluate(() => document.activeElement.id), 'account-phone');
      }

      await register(page, account);
      const options = page.getByLabel('دسته‌بندی').locator('option');
      assert.deepEqual(await options.allTextContents(), ['انتخاب دسته‌بندی', 'پرستار', 'داروخانه', 'بیمارستان', 'مرکز خدماتی']);
      const password = page.getByLabel('رمز عبور', { exact: true });
      assert.equal(await password.getAttribute('autocomplete'), 'new-password');
      await page.getByRole('button', { name: 'نمایش رمز' }).focus();
      await page.keyboard.press('Enter');
      assert.equal(await password.getAttribute('type'), 'text');
      await page.getByRole('button', { name: 'پنهان‌کردن رمز' }).click();
      assert.equal(await password.getAttribute('type'), 'password');

      const signup = page.getByRole('button', { name: 'ثبت‌نام', exact: true });
      if (i === 0) {
        let count = 0;
        const delay = async route => {
          count++;
          await new Promise(resolve => setTimeout(resolve, 350));
          await route.continue();
        };
        await page.route('**/api/auth/register', delay);
        await signup.focus();
        await page.keyboard.press('Enter');
        await page.getByRole('button', { name: 'در حال ارسال…' }).waitFor();
        await page.keyboard.press('Enter');
        await profile(page, account);
        assert.equal(count, 1);
        await page.unroute('**/api/auth/register', delay);
      } else {
        await signup.click();
        await profile(page, account);
      }
      await page.reload();
      await profile(page, account);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
      assert.equal(await page.evaluate(() => {
        const button = [...document.querySelectorAll('main button')].find(e => e.textContent === 'خروج از حساب');
        const nav = document.querySelector('.hamghadam-bottom-nav');
        return button.getBoundingClientRect().bottom <= nav.getBoundingClientRect().top;
      }), true);
      const cookies = await context.cookies();
      assert(cookies.some(cookie => cookie.name === '__Host-rahnama_session' &&
        cookie.httpOnly && cookie.secure && cookie.sameSite === 'Lax'));
      await page.getByRole('button', { name: 'خروج از حساب' }).click();
      await guest(page);
      assert.equal(await page.evaluate(async () => (await fetch('/api/auth/me')).status), 401);

      await page.getByLabel('شماره تماس').fill(account.normalized);
      await password.fill(i === 0 ? passphrase.trim() : passphrase);
      await page.getByRole('button', { name: 'ورود', exact: true }).click();
      if (i === 0) {
        await page.getByRole('alert').getByText('شماره تماس یا رمز عبور درست نیست.').waitFor();
        await password.fill(passphrase);
        await page.getByRole('button', { name: 'ورود', exact: true }).click();
      }
      await profile(page, account);
      assert.deepEqual(errors, []);
      console.log('PASS actual browser', width, account.category, 'registration, visibility, refresh, logout, login, navigation and isolated profile');
    }
    for (let i = 0; i < openContexts.length; i++) {
      const {cache, account} = await openContexts[i].pages()[0].evaluate(async () => {
        const response = await fetch('/api/auth/me');
        return {cache: response.headers.get('cache-control'), account: await response.json()};
      });
      assert.equal(cache, 'no-store');
      assert.deepEqual(account, {name: accounts[i].name, phone: accounts[i].normalized, category: accounts[i].category});
    }
    const page = openContexts[0].pages()[0];
    await page.getByRole('button', { name: 'خروج از حساب' }).click();
    await guest(page);
    await register(page, { ...accounts[0], phone: '۰۰۹۸ ۹۱۳۱۲۳۴۵۶۷' });
    await page.getByRole('button', { name: 'ثبت‌نام', exact: true }).click();
    await page.getByRole('alert').getByText('ثبت‌نام انجام نشد. اگر قبلاً حساب ساختی، وارد شو.').waitFor();

    let fetches = 0;
    const interruption = async route => {
      fetches++;
      await new Promise(resolve => setTimeout(resolve, 300));
      await route.abort();
    };
    await page.route('**/api/auth/me', interruption);
    await page.reload();
    await page.getByRole('status').getByText('در حال بررسی نشست…').waitFor();
    assert.equal(await page.locator('.account-form').count(), 0);
    await page.getByRole('alert').getByText('ارتباط با سرویس حساب برقرار نشد. دوباره تلاش کنید.').waitFor();
    assert.equal(fetches, 1);
    await page.unroute('**/api/auth/me', interruption);
    await page.getByRole('button', { name: 'تلاش دوباره' }).click();
    await guest(page);

    if (process.env.ACCOUNT_TEST_DB) {
      const update = spawnSync('python3', [
        '-c', 'import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute("UPDATE sheet_sessions SET expires_at=0"); c.commit()',
        process.env.ACCOUNT_TEST_DB
      ]);
      assert.equal(update.status, 0, update.stderr.toString());
      const expired = openContexts[1].pages()[0];
      await expired.reload();
      await guest(expired);
      assert.equal(await expired.locator('.account-details').count(), 0);
    }
    if (process.env.ACCOUNT_TEST_SHEET) {
      const check = spawnSync('python3', ['-c', `import sqlite3,sys,json
with sqlite3.connect(sys.argv[1]) as db:
  rows=db.execute("SELECT user_id, password_hash FROM Users").fetchall()
  print(json.dumps({"unique":len(set(r[0] for r in rows)),"count":len(rows),"only_argon2id":all(r[1].startswith("$argon2id$") for r in rows)}))
`, process.env.ACCOUNT_TEST_SHEET], {encoding:'utf8'});
      assert.equal(check.status, 0, check.stderr);
      assert.deepEqual(JSON.parse(check.stdout), {unique: 4, count: 4, only_argon2id: true});
    }
    console.log('PASS duplicate normalization, serial form submission, expiry and network error with retry');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
