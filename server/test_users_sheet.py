"""Explicit local emulator for a Users sheet. Use synthetic accounts only."""
import os
import sqlite3
from contextlib import closing
from dataclasses import astuple
from pathlib import Path

from account_store import AccountStoreError


class LocalUsersSheet:
    def __init__(self, file):
        self.file = Path(file).resolve()
        self.file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.file, os.O_WRONLY | os.O_CREAT, 0o600)
        os.close(fd)
        self.file.chmod(0o600)
        with closing(self.connect()) as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('''
                CREATE TABLE IF NOT EXISTS Users (
                    user_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    phone_normalized TEXT NOT NULL UNIQUE,
                    category TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
            ''')

    def connect(self):
        db = sqlite3.connect(self.file, timeout=5)
        db.row_factory = sqlite3.Row
        return db

    def create(self, record):
        try:
            with closing(self.connect()) as db, db:
                cursor = db.execute('''
                    INSERT INTO Users VALUES (?,?,?,?,?,?)
                    ON CONFLICT(phone_normalized) DO NOTHING
                ''', astuple(record))
                return cursor.rowcount == 1
        except sqlite3.Error as error:
            raise AccountStoreError('Test Users store failed.') from error

    def by_phone(self, phone):
        return self.find('SELECT user_id,name,phone_normalized,category,password_hash FROM Users WHERE phone_normalized=?', phone)

    def by_id(self, user_id):
        return self.find('SELECT user_id,name,phone_normalized,category FROM Users WHERE user_id=?', user_id)

    def find(self, sql, value):
        try:
            with closing(self.connect()) as db:
                row = db.execute(sql, (value,)).fetchone()
                return dict(row) if row is not None else None
        except sqlite3.Error as error:
            raise AccountStoreError('Test Users store failed.') from error
