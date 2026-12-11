#!/usr/bin/env python3
"""Local preview for a built site and its same-origin account API."""
import argparse
import json
import mimetypes
from pathlib import Path
from wsgiref.simple_server import WSGIRequestHandler, make_server

from account_api import AccountAPI
from account_store import SheetsAccountStore
from test_users_sheet import LocalUsersSheet


class QuietHandler(WSGIRequestHandler):
    def log_message(self, *args):
        pass


def preview_app(site, api):
    site = site.resolve()
    files = json.loads((site/'.hamghadam-deploy.json').read_text())['files']

    def serve(environ, start_response):
        path = environ.get('PATH_INFO', '/')
        if path.startswith('/api/'):
            return api(environ, start_response)
        name = path.lstrip('/')
        if name not in files:
            name = name.rstrip('/') + '/index.html' if name else 'index.html'
        if name in files:
            status = '200 OK'
        else:
            status, name = '404 Not Found', '404.html'
        if environ['REQUEST_METHOD'] not in {'GET', 'HEAD'}:
            start_response('405 Method Not Allowed', [('Content-Length', '0')])
            return []
        body = (site/name).read_bytes()
        mime = mimetypes.guess_type(name)[0] or 'application/octet-stream'
        if name.endswith(('.html', '.css', '.js')):
            mime += '; charset=utf-8'
        headers = [('Content-Type', mime), ('Content-Length', str(len(body))),
                   ('X-Robots-Tag', 'noindex, follow'),
                   ('Content-Security-Policy', "script-src 'self' 'unsafe-inline'; connect-src 'self'; form-action 'self'")]
        if name == 'profile/index.html':
            headers.append(('Cache-Control', 'no-store'))
        start_response(status, headers)
        return [] if environ['REQUEST_METHOD'] == 'HEAD' else [body]

    return serve


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--site', type=Path, required=True)
    parser.add_argument('--db', type=Path, required=True)
    parser.add_argument('--test-sheet', type=Path, help='Explicit local Users emulator for synthetic data')
    parser.add_argument('--port', type=int, default=8769)
    parser.add_argument('--bind', default='127.0.0.1')
    parser.add_argument('--origin')
    args = parser.parse_args()
    site, db = args.site.resolve(), args.db.resolve()
    if db == site or site in db.parents:
        parser.error('Keep the account database outside the public site directory.')
    origin = args.origin or f'http://127.0.0.1:{args.port}'
    if args.test_sheet:
        test_sheet = args.test_sheet.resolve()
        if test_sheet == db or test_sheet == site or site in test_sheet.parents:
            parser.error('Keep the test Users store separate from sessions and outside the public site directory.')
        accounts = LocalUsersSheet(test_sheet)
    else:
        try:
            accounts = SheetsAccountStore.from_env()
        except (KeyError, ValueError):
            parser.error('Configure the private Users bridge or pass --test-sheet for local testing.')
    api = AccountAPI(db, origin, accounts)
    with make_server(args.bind, args.port, preview_app(site, api), handler_class=QuietHandler) as server:
        print(f'Review server available on port {args.port}', flush=True)
        server.serve_forever()
