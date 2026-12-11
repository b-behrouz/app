"""Same-origin account API with server-side sessions and a Users sheet account store."""
import hashlib
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from threading import BoundedSemaphore
from urllib.parse import urlsplit
from uuid import uuid4

from argon2 import PasswordHasher, exceptions
from argon2.low_level import Type
from account_store import AccountRecord, AccountStoreError, CATEGORIES, HASH

SESSION_SECONDS = 12 * 60 * 60
ATTEMPT_WINDOW = 15 * 60
ATTEMPT_LIMITS = {'login': 20, 'register': 8}
MAX_BODY_BYTES = 8192
HASH_SLOTS = BoundedSemaphore(2)
PASSWORDS = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2,
                           hash_len=32, salt_len=16, type=Type.ID)
COOKIE = '__Host-rahnama_session'
PHONE = re.compile(r'0(?:9[0-9]{9}|(?:11|13|17|21|23|24|25|26|28|31|34|35|38|41|44|45|51|54|56|58|61|66|71|74|76|77|81|83|84|86|87)[0-9]{8})')
DIGITS = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789')
TOKEN = re.compile(r'[A-Za-z0-9_-]{43}')
RESPONSE_HEADERS = [('Content-Type', 'application/json; charset=utf-8'),
                    ('Cache-Control', 'no-store'), ('X-Content-Type-Options', 'nosniff')]
CREATE = '''
CREATE TABLE IF NOT EXISTS sheet_sessions (
    token_hash BLOB PRIMARY KEY,
    user_id TEXT NOT NULL,
    expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS sheet_sessions_expiry ON sheet_sessions(expires_at);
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


def password_hash(password, existing=None):
    if not HASH_SLOTS.acquire(blocking=False):
        raise RequestError('503 Service Unavailable', 'سرویس حساب مشغول است. دوباره تلاش کنید.')
    try:
        if existing is None:
            return PASSWORDS.hash(password)
        if not HASH.fullmatch(existing):
            raise AccountStoreError('Invalid stored password hash.')
        try:
            return PASSWORDS.verify(existing, password)
        except exceptions.VerifyMismatchError:
            return False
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
    return {'name': row['name'], 'phone': row['phone_normalized'], 'category': row['category']}


class AccountAPI:
    def __init__(self, database, origin, accounts):
        url = urlsplit(origin)
        if (not url.hostname or url.username or url.password or url.path or url.query or url.fragment or
                (url.scheme != 'https' and
                 not (url.scheme == 'http' and url.hostname in {'localhost', '127.0.0.1', '::1'}))):
            raise ValueError('RAHNAMA_ORIGIN must be an HTTPS origin or loopback HTTP development origin.')
        self.origin = origin
        self.accounts = accounts
        self.database = Path(database).resolve()
        self.database.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.database, os.O_WRONLY | os.O_CREAT, 0o600)
        os.close(fd)
        self.database.chmod(0o600)
        with closing(self.connect()) as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript(CREATE)
        self.dummy_hash = password_hash(secrets.token_urlsafe(32))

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

    def create_session(self, db, user_id, previous, now):
        token = secrets.token_urlsafe(32)
        expires = now + SESSION_SECONDS
        db.execute('DELETE FROM sheet_sessions WHERE token_hash=? OR expires_at<=?', (previous, now))
        db.execute('INSERT INTO sheet_sessions VALUES (?,?,?)', (token_digest(token), user_id, expires))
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
                    session = db.execute('SELECT user_id,expires_at FROM sheet_sessions WHERE token_hash=? AND expires_at>?',
                                         (previous, now)).fetchone()
                    account = self.accounts.by_id(session['user_id']) if session else None
                    if account is None:
                        raise RequestError('401 Unauthorized', 'برای مشاهدهٔ پروفایل وارد شوید.')
                    return response(start_response, '200 OK', account_data(account),
                                    [('X-Session-Expires', str(session['expires_at']))])
                data = read_json(environ)
                if operation == 'logout':
                    with db:
                        db.execute('DELETE FROM sheet_sessions WHERE token_hash=?', (previous,))
                    return response(start_response, '200 OK', {}, [cookie_header()])
                self.limit_attempts(db, operation, environ, now)
                name, phone, category, password = validate(data, operation == 'register')
                if operation == 'register':
                    hashed = password_hash(password)
                    created_at = datetime.fromtimestamp(now, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
                    record = AccountRecord(uuid4().hex, name, phone, category, hashed, created_at)
                    if not self.accounts.create(record):
                        raise RequestError('409 Conflict', 'ثبت‌نام انجام نشد. اگر قبلاً حساب ساختی، وارد شو.')
                    with db:
                        headers = self.create_session(db, record.user_id, previous, int(time.time()))
                    return response(start_response, '201 Created',
                                    {'name': name, 'phone': phone, 'category': category}, headers)
                account = self.accounts.by_phone(phone)
                if not password_hash(password, account['password_hash'] if account else self.dummy_hash) or account is None:
                    raise RequestError('401 Unauthorized', 'شماره تماس یا رمز عبور درست نیست.')
                with db:
                    headers = self.create_session(db, account['user_id'], previous, int(time.time()))
                return response(start_response, '200 OK', account_data(account), headers)
        except RequestError as error:
            headers = [('Retry-After', str(ATTEMPT_WINDOW))] if error.status.startswith('429') else []
            return response(start_response, error.status, error.payload, headers)
        except (AccountStoreError, sqlite3.Error, ValueError, MemoryError, exceptions.Argon2Error):
            return response(start_response, '503 Service Unavailable', {'message': 'سرویس حساب موقتاً در دسترس نیست. دوباره تلاش کنید.'})
