"""Read and write account rows through the private Users sheet bridge."""
import hashlib
import hmac
import json
import os
import re
import time
from dataclasses import asdict, dataclass, fields
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

CATEGORIES = frozenset({'nurse', 'pharmacy', 'hospital', 'service_center'})
USER_ID = re.compile(r'[a-f0-9]{32}')
HASH = re.compile(r'\$argon2id\$v=19\$m=65536,t=3,p=2\$[A-Za-z0-9+/]{22}\$[A-Za-z0-9+/]{43}')


class AccountStoreError(Exception):
    """The storage service could not authoritatively answer a request."""


@dataclass(frozen=True)
class AccountRecord:
    user_id: str
    name: str
    phone_normalized: str
    category: str
    password_hash: str
    created_at: str


COLUMNS = tuple(field.name for field in fields(AccountRecord))


class GoogleContentRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urlsplit(newurl)
        if code not in (301, 302, 303) or url.scheme != 'https' or url.netloc != 'script.googleusercontent.com':
            raise AccountStoreError('Unexpected account storage redirect.')
        return Request(newurl, headers={'Accept': 'application/json'})


class SheetsAccountStore:
    def __init__(self, url, key, opener=None):
        target = urlsplit(url)
        if (target.scheme != 'https' or target.netloc != 'script.google.com' or
                not re.fullmatch(r'/macros/s/[A-Za-z0-9_-]+/exec', target.path) or
                target.query or target.fragment):
            raise ValueError('Use an HTTPS Google Apps Script /exec URL for the Users bridge.')
        if not isinstance(key, str) or not re.fullmatch(r'[a-f0-9]{64}', key):
            raise ValueError('The Users bridge requires a 32-byte random key encoded in hex.')
        self.url = url
        self.key = key.encode('ascii')
        self.opener = opener or build_opener(GoogleContentRedirect()).open

    @classmethod
    def from_env(cls):
        return cls(os.environ['RAHNAMA_USERS_BRIDGE_URL'], os.environ['RAHNAMA_USERS_BRIDGE_KEY'])

    def _call(self, operation, **data):
        payload = json.dumps({'operation': operation, 'sent_at': int(time.time()), **data},
                             ensure_ascii=False, separators=(',', ':'))
        signature = hmac.new(self.key, payload.encode('utf-8'), hashlib.sha256).hexdigest()
        request = Request(self.url, data=json.dumps({'payload': payload, 'signature': signature},
                                                   ensure_ascii=False).encode('utf-8'),
                          headers={'Content-Type': 'application/json', 'Accept': 'application/json'})
        try:
            with self.opener(request, timeout=9) as reply:
                raw = reply.read(8193)
            if len(raw) > 8192:
                raise ValueError('Oversized bridge response.')
            result = json.loads(raw)
            if not isinstance(result, dict):
                raise ValueError('Invalid bridge response.')
            return result
        except (OSError, URLError, ValueError) as error:
            raise AccountStoreError('Account storage unavailable.') from error

    def create(self, record):
        result = self._call('create', account=asdict(record))
        status = result.get('status')
        if status == 'created':
            return True
        if status == 'duplicate':
            return False
        raise AccountStoreError('Account storage could not create the row.')

    def by_phone(self, phone):
        return self._find('by_phone', phone, include_hash=True)

    def by_id(self, user_id):
        return self._find('by_id', user_id, include_hash=False)

    def _find(self, operation, value, *, include_hash):
        result = self._call(operation, value=value)
        if result.get('status') == 'missing':
            return None
        account = result.get('account')
        required = {'user_id', 'name', 'phone_normalized', 'category'}
        if include_hash:
            required.add('password_hash')
        if (result.get('status') != 'found' or not isinstance(account, dict) or set(account) != required or
                any(not isinstance(account[key], str) for key in required) or
                account['category'] not in CATEGORIES or not USER_ID.fullmatch(account['user_id']) or
                account['user_id' if operation == 'by_id' else 'phone_normalized'] != value or
                (include_hash and not HASH.fullmatch(account['password_hash']))):
            raise AccountStoreError('Invalid account storage response.')
        return account
