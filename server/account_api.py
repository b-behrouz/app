"""Same-origin account API. SQLite and password hashing stay on the server."""
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from threading import BoundedSemaphore
from urllib.parse import urlsplit

CATEGORIES = {'nurse', 'pharmacy', 'hospital', 'service_center'}
SESSION_SECONDS = 12 * 60 * 60
ATTEMPT_WINDOW = 15 * 60
ATTEMPT_LIMITS = {'login': 20, 'register': 8}
MAX_BODY_BYTES = 8192
HASH_SLOTS = BoundedSemaphore(2)
COOKIE = '__Host-rahnama_session'
PHONE = re.compile(r'0(?:9[0-9]{9}|(?:11|13|17|21|23|24|25|26|28|31|34|35|38|41|44|45|51|54|56|58|61|66|71|74|76|77|81|83|84|86|87)[0-9]{8})')
DIGITS = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789')
TOKEN = re.compile(r'[A-Za-z0-9_-]{43}')
RESPONSE_HEADERS = [('Content-Type', 'application/json; charset=utf-8'),
                    ('Cache-Control', 'no-store'), ('X-Content-Type-Options', 'nosniff')]
CREATE = '''
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    phone TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL CHECK(category IN ('nurse','pharmacy','hospital','service_center')),
    salt BLOB NOT NULL,
    password_hash BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash BLOB PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_expiry ON sessions(expires_at);
CREATE TABLE IF NOT EXISTS attempts (
    operation TEXT NOT NULL,
    address_key BLOB NOT NULL,
    window_started INTEGER NOT NULL,
    count INTEGER NOT NULL,
    PRIMARY KEY(operation, address_key)
);
CREATE INDEX IF NOT EXISTS attempts_expiry ON attempts(window_started);
'''


def normalize_phone(value):
    value = re.sub(r'[\s()\-]', '', value.translate(DIGITS))
    if value.startswith('+98'):
        return '0' + value[3:]
    if value.startswith('0098'):
        return '0' + value[4:]
    return value


def password_hash(password, salt):
    if not HASH_SLOTS.acquire(blocking=False):
        raise RequestError('503 Service Unavailable', 'سرویس حساب مشغول است. دوباره تلاش کنید.')
    try:
        return hashlib.scrypt(password.encode('utf-8'), salt=salt, n=2**17, r=8, p=1,
                              dklen=32, maxmem=192 * 1024 * 1024)
    finally:
        HASH_SLOTS.release()


def token_digest(token):
    return hashlib.sha256(token.encode('ascii')).digest()


def cookie_header(token='', max_age=0):
    return ('Set-Cookie', f'{COOKIE}={token}; Path=/; Max-Age={max_age}; Secure; HttpOnly; SameSite=Lax')


def requested_token(environ):
    try:
        morsel = SimpleCookie(environ.get('HTTP_COOKIE', '')).get(COOKIE)
    except CookieError:
        return None
    return token_digest(morsel.value) if morsel and TOKEN.fullmatch(morsel.value) else None


def response(start_response, status, payload, headers=()):
    body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    start_response(status, [*RESPONSE_HEADERS, ('Content-Length', str(len(body))), *headers])
    return [body]


class RequestError(Exception):
    def __init__(self, status, message, fields=None):
        self.status = status
        self.payload = {'message': message}
        if fields:
            self.payload['fields'] = fields


def read_json(environ):
    if environ.get('CONTENT_TYPE', '').split(';', 1)[0].strip().lower() != 'application/json':
        raise RequestError('415 Unsupported Media Type', 'قالب درخواست نامعتبر است.')
    try:
        size = int(environ.get('CONTENT_LENGTH', ''))
    except ValueError:
        raise RequestError('400 Bad Request', 'درخواست نامعتبر است.') from None
    if not 0 < size <= MAX_BODY_BYTES:
        raise RequestError('413 Content Too Large', 'اندازهٔ درخواست نامعتبر است.')
    try:
        data = json.loads(environ['wsgi.input'].read(size).decode('utf-8'))
    except (ValueError, UnicodeError):
        raise RequestError('400 Bad Request', 'درخواست نامعتبر است.') from None
    if not isinstance(data, dict):
        raise RequestError('400 Bad Request', 'درخواست نامعتبر است.')
    return data


def validate(data, register):
    def value(field):
        item = data.get(field)
        if not isinstance(item, str):
            return ''
        try:
            item.encode('utf-8')
        except UnicodeError:
            return ''
        return item

    fields = {}
    phone = normalize_phone(value('phone'))
    if not PHONE.fullmatch(phone):
        fields['phone'] = 'شمارهٔ همراه یا شمارهٔ ثابت ایران با کد شهر را وارد کنید.'
    password = value('password')
    if not 1 <= len(password) <= 128 or (register and len(password) < 15):
        fields['password'] = ('رمز عبور باید بین ۱۵ تا ۱۲۸ نویسه باشد.' if register
                              else 'رمز عبور را وارد کنید.')
    name, category = value('name').strip(), value('category')
    if register:
        if not 1 <= len(name) <= 120 or any(ord(char) < 32 or ord(char) == 127 for char in name):
            fields['name'] = 'نام را با حداکثر ۱۲۰ نویسه وارد کنید.'
        if category not in CATEGORIES:
            fields['category'] = 'یکی از دسته‌بندی‌ها را انتخاب کنید.'
    if fields:
        raise RequestError('422 Unprocessable Content', 'ورودی‌های مشخص‌شده را بررسی کنید.', fields)
    return name, phone, category, password


def account_data(row):
    return {'name': row['name'], 'phone': row['phone'], 'category': row['category']}


class AccountAPI:
    def __init__(self, database, origin):
        url = urlsplit(origin)
        if (not url.hostname or url.username or url.password or url.path or url.query or url.fragment or
                (url.scheme != 'https' and
                 not (url.scheme == 'http' and url.hostname in {'localhost', '127.0.0.1', '::1'}))):
            raise ValueError('RAHNAMA_ORIGIN must be an HTTPS origin or loopback HTTP development origin.')
        self.origin = origin
        self.database = Path(database).resolve()
        self.database.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.database, os.O_WRONLY | os.O_CREAT, 0o600)
        os.close(fd)
        self.database.chmod(0o600)
        with closing(self.connect()) as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript(CREATE)
        self.dummy_salt = secrets.token_bytes(16)
        self.dummy_hash = password_hash(secrets.token_urlsafe(32), self.dummy_salt)

    def connect(self):
        db = sqlite3.connect(self.database, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        return db

    def limit_attempts(self, db, operation, environ, now):
        address = hashlib.sha256(environ.get('REMOTE_ADDR', 'unknown').encode('utf-8')).digest()
        window = now - ATTEMPT_WINDOW
        with db:
            db.execute('DELETE FROM attempts WHERE window_started <= ?', (window,))
            row = db.execute('''
                INSERT INTO attempts (operation,address_key,window_started,count) VALUES (?,?,?,1)
                ON CONFLICT(operation,address_key) DO UPDATE SET count=count+1
                RETURNING count
            ''', (operation, address, now)).fetchone()
        if row['count'] > ATTEMPT_LIMITS[operation]:
            raise RequestError('429 Too Many Requests', 'تلاش‌های زیادی انجام شده است. کمی بعد دوباره امتحان کنید.')

    def create_session(self, db, account_id, previous, now):
        token = secrets.token_urlsafe(32)
        expires = now + SESSION_SECONDS
        db.execute('DELETE FROM sessions WHERE token_hash=? OR expires_at<=?', (previous, now))
        db.execute('INSERT INTO sessions VALUES (?,?,?)', (token_digest(token), account_id, expires))
        return [cookie_header(token, SESSION_SECONDS), ('X-Session-Expires', str(expires))]

    def __call__(self, environ, start_response):
        operation = environ.get('PATH_INFO', '').removeprefix('/api/auth/')
        method = environ['REQUEST_METHOD']
        try:
            if operation not in ('me', 'register', 'login', 'logout'):
                raise RequestError('404 Not Found', 'این مسیر پیدا نشد.')
            if method != ('GET' if operation == 'me' else 'POST'):
                raise RequestError('405 Method Not Allowed', 'روش درخواست نامعتبر است.')
            if operation != 'me' and environ.get('HTTP_ORIGIN') != self.origin:
                raise RequestError('403 Forbidden', 'مبدأ درخواست نامعتبر است.')
            previous = requested_token(environ)
            now = int(time.time())
            with closing(self.connect()) as db:
                if operation == 'me':
                    row = db.execute('''
                        SELECT accounts.name,accounts.phone,accounts.category,sessions.expires_at
                        FROM sessions JOIN accounts ON accounts.id=sessions.account_id
                        WHERE sessions.token_hash=? AND expires_at>?
                    ''', (previous, now)).fetchone()
                    if row is None:
                        raise RequestError('401 Unauthorized', 'برای مشاهدهٔ پروفایل وارد شوید.')
                    return response(start_response, '200 OK', account_data(row),
                                    [('X-Session-Expires', str(row['expires_at']))])
                data = read_json(environ)
                if operation == 'logout':
                    with db:
                        db.execute('DELETE FROM sessions WHERE token_hash=?', (previous,))
                    return response(start_response, '200 OK', {}, [cookie_header()])
                self.limit_attempts(db, operation, environ, now)
                name, phone, category, password = validate(data, operation == 'register')
                if operation == 'register':
                    salt = secrets.token_bytes(16)
                    hashed = password_hash(password, salt)
                    with db:
                        row = db.execute('''
                            INSERT INTO accounts(name,phone,category,salt,password_hash) VALUES (?,?,?,?,?)
                            ON CONFLICT(phone) DO NOTHING
                            RETURNING id,name,phone,category
                        ''', (name, phone, category, salt, hashed)).fetchone()
                        if row is None:
                            raise RequestError('409 Conflict', 'ثبت‌نام انجام نشد. اگر قبلاً حساب ساختی، وارد شو.')
                        headers = self.create_session(db, row['id'], previous, now)
                    return response(start_response, '201 Created', account_data(row), headers)
                row = db.execute('SELECT * FROM accounts WHERE phone=?', (phone,)).fetchone()
                hashed = password_hash(password, row['salt'] if row else self.dummy_salt)
                if not hmac.compare_digest(hashed, row['password_hash'] if row else self.dummy_hash) or row is None:
                    raise RequestError('401 Unauthorized', 'شماره تماس یا رمز عبور درست نیست.')
                with db:
                    headers = self.create_session(db, row['id'], previous, now)
                return response(start_response, '200 OK', account_data(row), headers)
        except RequestError as error:
            headers = [('Retry-After', str(ATTEMPT_WINDOW))] if error.status.startswith('429') else []
            return response(start_response, error.status, error.payload, headers)
        except (sqlite3.Error, ValueError, MemoryError):
            return response(start_response, '503 Service Unavailable', {'message': 'سرویس حساب موقتاً در دسترس نیست. دوباره تلاش کنید.'})
