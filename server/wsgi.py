"""Configure the production WSGI server to dispatch /api/auth/* here."""
import os

from account_api import AccountAPI

application = AccountAPI(os.environ['RAHNAMA_ACCOUNT_DB'], os.environ['RAHNAMA_ORIGIN'])
