import sqlite3, os
from . import config as C
def conn():
    c = sqlite3.connect(os.path.join(C.DATA, "app.db"), check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c
def init():
    c = conn()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS emotion_log(id INTEGER PRIMARY KEY, day TEXT, label TEXT, score INTEGER, risk INTEGER, topic TEXT);
    CREATE TABLE IF NOT EXISTS alerts(id INTEGER PRIMARY KEY, ts TEXT, kind TEXT, detail TEXT);
    CREATE TABLE IF NOT EXISTS legacy(id TEXT PRIMARY KEY, recipient TEXT, contact TEXT, audio_path TEXT, transcript TEXT,
        trigger_type TEXT, trigger_value TEXT, status TEXT, token TEXT, created TEXT);
    CREATE TABLE IF NOT EXISTS trusted(id INTEGER PRIMARY KEY, name TEXT, contact TEXT, token TEXT, confirmed INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS profile(id INTEGER PRIMARY KEY, name TEXT, lang TEXT);
    CREATE TABLE IF NOT EXISTS absence(id INTEGER PRIMARY KEY, level INTEGER DEFAULT 0, last_seen TEXT);
    """)
    c.commit(); c.close()
