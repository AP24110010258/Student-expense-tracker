import sqlite3
import os

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'expenses.db')

def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_connection()

    # Users table
    conn.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            username      TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL
        )
    ''')

    # Expenses table (ensure user_id exists)
    conn.execute('''
        CREATE TABLE IF NOT EXISTS expenses (
            id       INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id  INTEGER DEFAULT 1,
            title    TEXT    NOT NULL,
            amount   REAL    NOT NULL,
            category TEXT    NOT NULL,
            date     TEXT    NOT NULL
        )
    ''')
    # Use a dummy alter if it's already there but missing user_id
    try: conn.execute('ALTER TABLE expenses ADD COLUMN user_id INTEGER DEFAULT 1')
    except: pass

    # Income table
    conn.execute('''
        CREATE TABLE IF NOT EXISTS income (
            id      INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER DEFAULT 1,
            source  TEXT    NOT NULL,
            amount  REAL    NOT NULL,
            date    TEXT    NOT NULL
        )
    ''')
    try: conn.execute('ALTER TABLE income ADD COLUMN user_id INTEGER DEFAULT 1')
    except: pass

    # Budgets table (User-specific)
    # Re-check if it has user_id, if not, recreate
    try:
        conn.execute('SELECT user_id FROM budgets LIMIT 1')
    except:
        conn.execute('DROP TABLE IF EXISTS budgets')
        conn.execute('''
            CREATE TABLE budgets (
                user_id      INTEGER NOT NULL,
                category     TEXT NOT NULL,
                limit_amount REAL NOT NULL,
                PRIMARY KEY (user_id, category)
            )
        ''')

    # Subscriptions table
    conn.execute('''
        CREATE TABLE IF NOT EXISTS subscriptions (
            id       INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id  INTEGER NOT NULL,
            title    TEXT    NOT NULL,
            amount   REAL    NOT NULL,
            category TEXT    NOT NULL,
            next_date TEXT   NOT NULL
        )
    ''')

    conn.commit()
    conn.close()