import io
import json
import sqlite3
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from account_api import AccountAPI, ATTEMPT_LIMITS, COOKIE

ORIGIN = 'http://127.0.0.1:8769'
PASSPHRASE = '  یک عبارت آزمایشی طولانی  '
FIRST = {'name': '  نام آزمایشی  ', 'phone': '+۹۸ ۵۱-۳۲۱۲۳۴۵۶',
         'category': 'pharmacy', 'password': PASSPHRASE}


class AccountAPITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'accounts.sqlite3'
        self.api = AccountAPI(self.path, ORIGIN)

    def call(self, operation, data=None, cookie='', origin=ORIGIN):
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
        payload = json.loads(b''.join(self.api(environ, start)))
        self.assertEqual(result[1]['Cache-Control'], 'no-store')
        return (*result, payload)

    def test_atomic_registration_and_account_isolation(self):
        duplicate = {**FIRST, 'name': 'دیگر', 'phone': '٠٠٩٨٥١٣٢١٢٣٤٥٦', 'category': 'nurse'}
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda data: self.call('register', data), [FIRST, duplicate]))
        self.assertEqual(sorted(res[0] for res in responses), [201, 409])
        _, headers, profile = next(res for res in responses if res[0] == 201)
        self.assertEqual(profile['phone'], '05132123456')
        self.assertEqual(set(profile), {'name', 'phone', 'category'})
        self.assertEqual(profile['name'], profile['name'].strip())
        raw_cookie = headers['Set-Cookie']
        self.assertTrue(raw_cookie.startswith(COOKIE + '='))
        for flag in ('Secure', 'HttpOnly', 'SameSite=Lax', 'Path=/'):
            self.assertIn(flag, raw_cookie)
        cookie = raw_cookie.split(';')[0]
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
            salt, hashed = db.execute('SELECT salt,password_hash FROM accounts').fetchone()
            self.assertEqual(len(salt), 16)
            self.assertEqual(len(hashed), 32)
            self.assertNotIn(PASSPHRASE.encode(), self.path.read_bytes())
            db.execute('UPDATE sessions SET expires_at=0')
        self.assertEqual(self.call('me', cookie=cookie)[0], 401)
        wrong = self.call('login', {'phone': FIRST['phone'], 'password': PASSPHRASE.strip()})
        unknown = self.call('login', {'phone': '09123456789', 'password': PASSPHRASE})
        self.assertEqual((wrong[0], wrong[2]), (unknown[0], unknown[2]))
        self.assertEqual(wrong[0], 401)

    def test_rate_limit_applies_to_repeated_requests(self):
        for _ in range(ATTEMPT_LIMITS['register']):
            self.assertEqual(self.call('register')[0], 422)
        self.assertEqual(self.call('register', FIRST)[0], 429)


if __name__ == '__main__':
    unittest.main()
