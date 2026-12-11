import hashlib
import hmac
import io
import json
import sqlite3
import sys
import tempfile
import secrets
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from account_api import AccountAPI, ATTEMPT_LIMITS, COOKIE
from account_store import AccountRecord, AccountStoreError, COLUMNS, HASH, SheetsAccountStore
from test_users_sheet import LocalUsersSheet

ORIGIN = 'http://127.0.0.1:8769'
PASSPHRASE = '  یک عبارت آزمایشی طولانی  '
FIRST = {'name': '  نام آزمایشی  ', 'phone': '+۹۸ ۵۱-۳۲۱۲۳۴۵۶',
         'category': 'pharmacy', 'password': PASSPHRASE}


class AccountAPITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'accounts.sqlite3'
        self.sheet_path = Path(self.temp.name) / 'users-sheet.sqlite3'
        self.api = AccountAPI(self.path, ORIGIN, LocalUsersSheet(self.sheet_path))

    def call(self, operation, data=None, cookie='', origin=ORIGIN, api=None):
        body = json.dumps(data or {}).encode()
        environ = {
            'PATH_INFO': '/api/auth/' + operation,
            'REQUEST_METHOD': 'GET' if operation == 'me' else 'POST',
            'HTTP_ORIGIN': origin, 'REMOTE_ADDR': '127.0.0.1', 'HTTP_COOKIE': cookie,
            'CONTENT_TYPE': 'application/json', 'CONTENT_LENGTH': str(len(body)),
            'wsgi.input': io.BytesIO(body),
        }
        def start(status, headers):
            result.extend([int(status.split()[0]), dict(headers)])
        result = []
        payload = json.loads(b''.join((api or self.api)(environ, start)))
        self.assertEqual(result[1]['Cache-Control'], 'no-store')
        return (*result, payload)

    def test_atomic_registration_and_account_isolation(self):
        duplicate = {**FIRST, 'name': 'دیگر', 'phone': '٠٠٩٨٥١٣٢١٢٣٤٥٦', 'category': 'nurse'}
        other = AccountAPI(Path(self.temp.name) / 'other-sessions.sqlite3', ORIGIN,
                           LocalUsersSheet(self.sheet_path))
        with ThreadPoolExecutor(max_workers=2) as pool:
            requests = [pool.submit(self.call, 'register', FIRST),
                        pool.submit(self.call, 'register', duplicate, api=other)]
            responses = [request.result() for request in requests]
        self.assertEqual(sorted(res[0] for res in responses), [201, 409])
        _, headers, profile = next(res for res in responses if res[0] == 201)
        with sqlite3.connect(self.sheet_path) as sheet:
            self.assertEqual(sheet.execute('SELECT count(*) FROM Users').fetchone()[0], 1)
        self.assertEqual(profile['phone'], '05132123456')
        self.assertEqual(set(profile), {'name', 'phone', 'category'})
        self.assertEqual(profile['name'], profile['name'].strip())
        raw_cookie = headers['Set-Cookie']
        self.assertTrue(raw_cookie.startswith(COOKIE + '='))
        for flag in ('Secure', 'HttpOnly', 'SameSite=Lax', 'Path=/'):
            self.assertIn(flag, raw_cookie)
        cookie = raw_cookie.split(';')[0]
        if responses[1][0] == 201:
            self.api = other
        self.assertEqual(self.call('me', cookie=cookie)[2], profile)
        self.assertEqual(self.call('me')[0], 401)
        self.assertEqual(self.call('logout', cookie=cookie, origin='https://other.example')[0], 403)
        self.assertEqual(self.call('me', cookie=cookie)[0], 200)
        logged_in = self.call('login', {'phone': '05132123456', 'password': PASSPHRASE}, cookie)
        self.assertEqual(logged_in[0], 200)
        new_cookie = logged_in[1]['Set-Cookie'].split(';')[0]
        self.assertNotEqual(new_cookie, cookie)
        self.assertEqual(self.call('me', cookie=cookie)[0], 401)
        self.assertEqual(self.call('logout', cookie=new_cookie)[0], 200)
        self.assertEqual(self.call('me', cookie=new_cookie)[0], 401)

    def test_validation_expiration_and_credential_errors(self):
        status, _, error = self.call('register', {'name': '  ', 'phone': '0097invalid',
                                                  'category': 'admin', 'password': 'short'})
        self.assertEqual(status, 422)
        self.assertEqual(set(error['fields']), {'name', 'phone', 'category', 'password'})
        _, headers, _ = self.call('register', FIRST)
        cookie = headers['Set-Cookie'].split(';')[0]
        with sqlite3.connect(self.path) as db:
            db.execute('UPDATE sheet_sessions SET expires_at=0')
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertEqual(tables, {'sheet_sessions', 'attempts'})
        with sqlite3.connect(self.sheet_path) as sheet:
            columns = tuple(row[1] for row in sheet.execute('PRAGMA table_info(Users)'))
            self.assertEqual(columns, COLUMNS)
            records = sheet.execute('SELECT password_hash FROM Users').fetchall()
            self.assertEqual(len(records), 1)
            self.assertRegex(records[0][0], HASH)
            self.assertNotIn(PASSPHRASE, records[0][0])
        self.assertEqual(self.call('me', cookie=cookie)[0], 401)
        wrong = self.call('login', {'phone': FIRST['phone'], 'password': PASSPHRASE.strip()})
        unknown = self.call('login', {'phone': '09123456789', 'password': PASSPHRASE})
        self.assertEqual((wrong[0], wrong[2]), (unknown[0], unknown[2]))
        self.assertEqual(wrong[0], 401)

    def test_rate_limit_applies_to_repeated_requests(self):
        for _ in range(ATTEMPT_LIMITS['register']):
            self.assertEqual(self.call('register')[0], 422)
        self.assertEqual(self.call('register', FIRST)[0], 429)


class SheetsTransportTests(unittest.TestCase):
    def test_signed_requests_and_rejection(self):
        key = secrets.token_hex(32)
        record = AccountRecord('a' * 32, '=نمونه', '05132123456', 'pharmacy',
                               '$argon2id$v=19$m=65536,t=3,p=2$' + 'A' * 22 + '$' + 'B' * 43,
                               '2026-12-11T00:00:00Z')
        calls = []

        def opener(request, timeout):
            self.assertEqual(request.get_method(), 'POST')
            envelope = json.loads(request.data)
            expected = hmac.new(key.encode(), envelope['payload'].encode(), hashlib.sha256).hexdigest()
            self.assertEqual(envelope['signature'], expected)
            payload = json.loads(envelope['payload'])
            calls.append(payload)
            result = replies.pop(0)
            return io.BytesIO(json.dumps(result).encode())

        replies = [{'status': 'created'}, {'status': 'found', 'account': {
            'user_id': record.user_id, 'name': record.name, 'phone_normalized': record.phone_normalized,
            'category': record.category, 'password_hash': record.password_hash}},
            {'status': 'unavailable'}]
        store = SheetsAccountStore('https://script.google.com/macros/s/example/exec', key, opener)
        self.assertTrue(store.create(record))
        self.assertEqual(set(calls[0]['account']), set(COLUMNS))
        self.assertEqual(calls[0]['account']['name'], '=نمونه')
        self.assertNotIn('password', calls[0]['account'])
        self.assertEqual(store.by_phone(record.phone_normalized)['user_id'], record.user_id)
        with self.assertRaises(AccountStoreError):
            store.by_id(record.user_id)


if __name__ == '__main__':
    unittest.main()
