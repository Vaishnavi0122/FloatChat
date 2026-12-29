"""Small local account and guest quota store for the FloatChat demo."""
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "floatchat_auth.sqlite3"
FREE_QUESTIONS = 5
SESSION_SECONDS = 30 * 24 * 60 * 60
PBKDF2_ROUNDS = 310_000


def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=15000")
    return conn


def init_db():
    with connect() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                salt TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS guest_usage (
                guest_hash TEXT PRIMARY KEY,
                question_count INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
        """)
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('cookie_secret',?)", (secrets.token_hex(32),))


def _digest(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _secret():
    init_db()
    with connect() as conn:
        return conn.execute("SELECT value FROM settings WHERE key='cookie_secret'").fetchone()[0]


def guest_cookie_value(token):
    signature = hmac.new(_secret().encode(), token.encode(), hashlib.sha256).hexdigest()
    return f"{token}.{signature}"


def guest_token_from_cookie(value):
    if not value or "." not in value:
        return None
    token, signature = value.rsplit(".", 1)
    expected = hmac.new(_secret().encode(), token.encode(), hashlib.sha256).hexdigest()
    return token if hmac.compare_digest(signature, expected) else None


def new_guest():
    token = secrets.token_urlsafe(32)
    guest_token_from_cookie(guest_cookie_value(token))  # initializes the store
    return token, guest_cookie_value(token)


def guest_count(token):
    init_db()
    with connect() as conn:
        row = conn.execute("SELECT question_count FROM guest_usage WHERE guest_hash=?", (_digest(token),)).fetchone()
        return row[0] if row else 0


def consume_guest_question(token):
    init_db()
    with connect() as conn:
        guest_hash = _digest(token)
        conn.execute("INSERT OR IGNORE INTO guest_usage(guest_hash,question_count) VALUES(?,0)", (guest_hash,))
        cursor = conn.execute("UPDATE guest_usage SET question_count=question_count+1 WHERE guest_hash=? AND question_count<?", (guest_hash, FREE_QUESTIONS))
        count = conn.execute("SELECT question_count FROM guest_usage WHERE guest_hash=?", (guest_hash,)).fetchone()[0]
        return count if cursor.rowcount else None


def _password_hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), PBKDF2_ROUNDS).hex()


def create_user(email, password):
    email = email.strip().lower()
    if len(email) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]{2,}", email):
        raise ValueError("Enter a valid email address.")
    if len(password) < 10 or len(password) > 256:
        raise ValueError("Use a password between 10 and 256 characters.")
    salt = secrets.token_hex(16)
    hashed = _password_hash(password, salt)
    init_db()
    with connect() as conn:
        try:
            cursor = conn.execute("INSERT INTO users(email,salt,password_hash,created_at) VALUES(?,?,?,?)", (email, salt, hashed, int(time.time())))
        except sqlite3.IntegrityError as exc:
            raise ValueError("An account with that email already exists. Log in instead.") from exc
        return {"id": cursor.lastrowid, "email": email}


def verify_user(email, password):
    init_db()
    with connect() as conn:
        row = conn.execute("SELECT id,email,salt,password_hash FROM users WHERE email=?", (email.strip().lower(),)).fetchone()
    # Perform a PBKDF2 operation for unknown addresses too, reducing timing differences.
    salt = row["salt"] if row else "00" * 16
    candidate = _password_hash(password, salt)
    if not row or not hmac.compare_digest(candidate, row["password_hash"]):
        return None
    return {"id": row["id"], "email": row["email"]}


def create_session(user_id):
    token = secrets.token_urlsafe(32)
    init_db()
    with connect() as conn:
        conn.execute("DELETE FROM sessions WHERE expires_at<=?", (int(time.time()),))
        conn.execute("INSERT INTO sessions(token_hash,user_id,expires_at) VALUES(?,?,?)", (_digest(token), user_id, int(time.time()) + SESSION_SECONDS))
    return token


def user_for_session(token):
    if not token:
        return None
    init_db()
    with connect() as conn:
        row = conn.execute("SELECT users.id,users.email FROM sessions JOIN users ON users.id=sessions.user_id WHERE sessions.token_hash=? AND sessions.expires_at>?", (_digest(token), int(time.time()))).fetchone()
    return dict(row) if row else None


def delete_session(token):
    if token:
        init_db()
        with connect() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash=?", (_digest(token),))
