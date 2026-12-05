import sqlite3
import os
import json
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DICT_DB_PATH = os.path.join(BASE_DIR, "dict_hh.db")
USER_DB_PATH = os.path.join(BASE_DIR, "user_data.db")


def hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100000).hex()


def verify_password(password: str, salt: str, password_hash: str) -> bool:
    return secrets.compare_digest(hash_password(password, salt), password_hash)


def get_dict_connection():
    """Connect to dict_hh.db in read-only mode."""
    if not os.path.isfile(DICT_DB_PATH):
        raise FileNotFoundError(f"Offline dictionary database not found: {DICT_DB_PATH}")

    db_uri = f"{Path(DICT_DB_PATH).resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(db_uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def get_user_connection():
    """Connect to user_data.db."""
    conn = sqlite3.connect(USER_DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_user_db():
    """Initialize user_data.db tables if not already present."""
    conn = get_user_connection()
    c = conn.cursor()
    try:
        c.execute("""
        CREATE TABLE IF NOT EXISTS vocab_words (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            word TEXT NOT NULL,
            meaning TEXT NOT NULL,
            pronounce TEXT,
            example TEXT,
            synonyms TEXT DEFAULT '[]',
            antonyms TEXT DEFAULT '[]',
            status TEXT DEFAULT 'new',
            repetition INTEGER DEFAULT 0,
            interval INTEGER DEFAULT 1,
            ease_factor REAL DEFAULT 2.5,
            next_review TEXT NOT NULL,
            created_at TEXT NOT NULL,
            last_reviewed TEXT,
            review_count INTEGER DEFAULT 0,
            correct_count INTEGER DEFAULT 0,
            user_id INTEGER DEFAULT 1,
            UNIQUE(user_id, word)
        )
        """)
        c.execute("""
        CREATE INDEX IF NOT EXISTS idx_vocab_word ON vocab_words(word);
        """)
        c.execute("""
        CREATE INDEX IF NOT EXISTS idx_vocab_next_review ON vocab_words(next_review);
        """)
        c.execute("""
        CREATE TABLE IF NOT EXISTS app_settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )
        """)
        c.execute("""
        INSERT OR IGNORE INTO app_settings (key, value)
        VALUES ('vocab_lifecycle_migrated', '0')
        """)
        migrated = c.execute(
            "SELECT value FROM app_settings WHERE key = 'vocab_lifecycle_migrated'"
        ).fetchone()
        if migrated["value"] != "1":
            c.execute("""
            UPDATE vocab_words
            SET status = CASE
                WHEN status = 'mastered' THEN 'mastered'
                WHEN COALESCE(review_count, 0) > 0 OR last_reviewed IS NOT NULL THEN 'learning'
                ELSE 'new'
            END
            WHERE status NOT IN ('new', 'learning', 'mastered')
               OR (status = 'learning' AND COALESCE(review_count, 0) = 0 AND last_reviewed IS NULL)
            """)
            c.execute("""
            UPDATE app_settings SET value = '1'
            WHERE key = 'vocab_lifecycle_migrated'
            """)

        # Migrate old vocab_words table if it has global single-column UNIQUE(word)
        schema_row = c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='vocab_words'").fetchone()
        if schema_row and "word TEXT UNIQUE" in schema_row[0]:
            cols = [col["name"] for col in c.execute("PRAGMA table_info(vocab_words)").fetchall()]
            uid_expr = "COALESCE(user_id, 1)" if "user_id" in cols else "1"
            c.execute("""
            CREATE TABLE vocab_words_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                word TEXT NOT NULL,
                meaning TEXT NOT NULL,
                pronounce TEXT,
                example TEXT,
                synonyms TEXT DEFAULT '[]',
                antonyms TEXT DEFAULT '[]',
                status TEXT DEFAULT 'new',
                repetition INTEGER DEFAULT 0,
                interval INTEGER DEFAULT 1,
                ease_factor REAL DEFAULT 2.5,
                next_review TEXT NOT NULL,
                created_at TEXT NOT NULL,
                last_reviewed TEXT,
                review_count INTEGER DEFAULT 0,
                correct_count INTEGER DEFAULT 0,
                user_id INTEGER DEFAULT 1,
                UNIQUE(user_id, word)
            )
            """)
            c.execute(f"""
            INSERT INTO vocab_words_new (
                id, word, meaning, pronounce, example, synonyms, antonyms,
                status, repetition, interval, ease_factor, next_review, created_at,
                last_reviewed, review_count, correct_count, user_id
            )
            SELECT 
                id, word, meaning, pronounce, example, synonyms, antonyms,
                status, repetition, interval, ease_factor, next_review, created_at,
                last_reviewed, review_count, correct_count, {uid_expr}
            FROM vocab_words
            """)
            c.execute("DROP TABLE vocab_words")
            c.execute("ALTER TABLE vocab_words_new RENAME TO vocab_words")
            c.execute("CREATE INDEX IF NOT EXISTS idx_vocab_word ON vocab_words(word)")
            c.execute("CREATE INDEX IF NOT EXISTS idx_vocab_next_review ON vocab_words(next_review)")
            c.execute("CREATE INDEX IF NOT EXISTS idx_vocab_user ON vocab_words(user_id)")

        # Create users and sessions tables for authentication & multi-user support
        c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            salt TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            display_name TEXT,
            created_at TEXT NOT NULL,
            last_login TEXT,
            xp INTEGER DEFAULT 50,
            streak INTEGER DEFAULT 1,
            last_checkin TEXT DEFAULT '',
            is_active INTEGER DEFAULT 1
        )
        """)
        c.execute("""
        CREATE TABLE IF NOT EXISTS sessions (
            token TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
        """)
        c.execute("""
        CREATE TABLE IF NOT EXISTS custom_dict (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            word TEXT UNIQUE NOT NULL COLLATE NOCASE,
            pronounce TEXT DEFAULT '',
            description TEXT NOT NULL,
            html TEXT DEFAULT '',
            added_by INTEGER DEFAULT 1,
            created_at TEXT NOT NULL
        )
        """)
        c.execute("CREATE INDEX IF NOT EXISTS idx_custom_dict_word ON custom_dict(word)")

        # Check and add user_id column to vocab_words if needed
        c.execute("PRAGMA table_info(vocab_words)")
        cols = [col["name"] for col in c.fetchall()]
        if "user_id" not in cols:
            c.execute("ALTER TABLE vocab_words ADD COLUMN user_id INTEGER DEFAULT 1")
            c.execute("CREATE INDEX IF NOT EXISTS idx_vocab_user ON vocab_words(user_id)")

        # Ensure default admin account exists (admin / admin123)
        admin_user = c.execute("SELECT id FROM users WHERE role = 'admin' LIMIT 1").fetchone()
        if not admin_user:
            salt = secrets.token_hex(16)
            pw_hash = hash_password("admin123", salt)
            now_iso = datetime.now(timezone.utc).isoformat()
            cur_xp = 100
            cur_streak = 1
            c.execute("""
                INSERT OR IGNORE INTO users (id, username, password_hash, salt, role, display_name, created_at, xp, streak)
                VALUES (1, 'admin', ?, ?, 'admin', 'Quản Trị Viên', ?, ?, ?)
            """, (pw_hash, salt, now_iso, cur_xp, cur_streak))

        # Set default settings if not exists
        c.execute("INSERT OR IGNORE INTO app_settings (key, value) VALUES ('review_cycle', '60')")  # seconds
        c.execute("INSERT OR IGNORE INTO app_settings (key, value) VALUES ('speech_voice', 'en-US')")
        c.execute("INSERT OR IGNORE INTO app_settings (key, value) VALUES ('speech_rate', '1.0')")
        c.execute("INSERT OR IGNORE INTO app_settings (key, value) VALUES ('user_xp', '50')")
        c.execute("INSERT OR IGNORE INTO app_settings (key, value) VALUES ('user_streak', '1')")
        c.execute("INSERT OR IGNORE INTO app_settings (key, value) VALUES ('last_checkin', '')")
        c.execute("INSERT OR IGNORE INTO app_settings (key, value) VALUES ('lock_enabled', '0')")
        conn.commit()
    finally:
        conn.close()


# --- Authentication & User Management ---

def register_user(username: str, password: str, display_name: str = "", role: str = "user"):
    username = username.strip()
    if not username or len(username) < 3:
        raise ValueError("Tên đăng nhập phải có ít nhất 3 ký tự")
    if len(username) > 30:
        raise ValueError("Tên đăng nhập không được quá 30 ký tự")
    if not password or len(password) < 4:
        raise ValueError("Mật khẩu phải có ít nhất 4 ký tự")

    conn = get_user_connection()
    c = conn.cursor()
    try:
        existing = c.execute("SELECT id FROM users WHERE LOWER(username) = LOWER(?)", (username,)).fetchone()
        if existing:
            raise ValueError(f"Tên đăng nhập '{username}' đã được sử dụng")

        salt = secrets.token_hex(16)
        pw_hash = hash_password(password, salt)
        now_iso = datetime.now(timezone.utc).isoformat()
        disp_name = display_name.strip() or username

        c.execute("""
            INSERT INTO users (username, password_hash, salt, role, display_name, created_at, xp, streak, is_active)
            VALUES (?, ?, ?, ?, ?, ?, 50, 1, 1)
        """, (username, pw_hash, salt, role, disp_name, now_iso))
        conn.commit()
        user_id = c.lastrowid
        return {
            "id": user_id,
            "username": username,
            "display_name": disp_name,
            "role": role,
            "created_at": now_iso,
            "xp": 50,
            "streak": 1,
            "is_active": 1
        }
    finally:
        conn.close()


def authenticate_user(username: str, password: str):
    username = username.strip()
    if not username or not password:
        return None
    conn = get_user_connection()
    c = conn.cursor()
    try:
        row = c.execute("SELECT * FROM users WHERE LOWER(username) = LOWER(?) AND is_active = 1", (username,)).fetchone()
        if not row:
            return None
        if not verify_password(password, row["salt"], row["password_hash"]):
            return None

        now_iso = datetime.now(timezone.utc).isoformat()
        c.execute("UPDATE users SET last_login = ? WHERE id = ?", (now_iso, row["id"]))
        conn.commit()

        user = dict(row)
        user.pop("password_hash", None)
        user.pop("salt", None)
        user["last_login"] = now_iso
        return user
    finally:
        conn.close()


def create_session(user_id: int, days_valid: int = 30) -> str:
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(days=days_valid)
    conn = get_user_connection()
    c = conn.cursor()
    try:
        c.execute(
            "INSERT INTO sessions (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (token, user_id, now.isoformat(), expires.isoformat())
        )
        conn.commit()
        return token
    finally:
        conn.close()


def get_user_by_token(token: str):
    if not token:
        return None
    conn = get_user_connection()
    c = conn.cursor()
    try:
        now_iso = datetime.now(timezone.utc).isoformat()
        row = c.execute("""
            SELECT u.* FROM users u
            JOIN sessions s ON u.id = s.user_id
            WHERE s.token = ? AND s.expires_at > ? AND u.is_active = 1
        """, (token, now_iso)).fetchone()
        if not row:
            return None
        user = dict(row)
        user.pop("password_hash", None)
        user.pop("salt", None)
        return user
    finally:
        conn.close()


def delete_session(token: str):
    if not token:
        return
    conn = get_user_connection()
    c = conn.cursor()
    try:
        c.execute("DELETE FROM sessions WHERE token = ?", (token,))
        conn.commit()
    finally:
        conn.close()


def get_user_by_id(user_id: int):
    if not user_id:
        return None
    conn = get_user_connection()
    c = conn.cursor()
    try:
        row = c.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row:
            return None
        user = dict(row)
        user.pop("password_hash", None)
        user.pop("salt", None)
        return user
    finally:
        conn.close()


# --- Admin Management Functions ---

def admin_get_all_users():
    conn = get_user_connection()
    c = conn.cursor()
    try:
        c.execute("PRAGMA table_info(vocab_words)")
        has_user_id = any(col["name"] == "user_id" for col in c.fetchall())

        if has_user_id:
            rows = c.execute("""
                SELECT u.id, u.username, u.display_name, u.role, u.created_at, u.last_login,
                       u.xp, u.streak, u.is_active,
                       COUNT(v.id) as vocab_count,
                       SUM(CASE WHEN v.status = 'mastered' THEN 1 ELSE 0 END) as mastered_count
                FROM users u
                LEFT JOIN vocab_words v ON u.id = v.user_id
                GROUP BY u.id
                ORDER BY u.id ASC
            """).fetchall()
        else:
            rows = c.execute("""
                SELECT u.id, u.username, u.display_name, u.role, u.created_at, u.last_login,
                       u.xp, u.streak, u.is_active,
                       0 as vocab_count,
                       0 as mastered_count
                FROM users u
                ORDER BY u.id ASC
            """).fetchall()

        users = []
        for r in rows:
            d = dict(r)
            d["vocab_count"] = d.get("vocab_count") or 0
            d["mastered_count"] = d.get("mastered_count") or 0
            users.append(d)
        return users
    finally:
        conn.close()


def admin_create_user(username: str, password: str, display_name: str = "", role: str = "user"):
    if role not in ("admin", "user"):
        role = "user"
    return register_user(username, password, display_name, role)


def admin_update_user_role(admin_user_id: int, target_user_id: int, new_role: str):
    if new_role not in ("admin", "user"):
        raise ValueError("Vai trò không hợp lệ (chỉ chấp nhận 'admin' hoặc 'user')")

    conn = get_user_connection()
    c = conn.cursor()
    try:
        target = c.execute("SELECT * FROM users WHERE id = ?", (target_user_id,)).fetchone()
        if not target:
            raise ValueError("Không tìm thấy tài khoản người dùng")

        if admin_user_id == target_user_id and new_role != "admin":
            admin_count = c.execute("SELECT COUNT(*) FROM users WHERE role = 'admin' AND is_active = 1").fetchone()[0]
            if admin_count <= 1:
                raise ValueError("Không thể hạ quyền của quản trị viên duy nhất trong hệ thống")

        c.execute("UPDATE users SET role = ? WHERE id = ?", (new_role, target_user_id))
        conn.commit()
        return True
    finally:
        conn.close()


def admin_reset_password(target_user_id: int, new_password: str):
    if not new_password or len(new_password) < 4:
        raise ValueError("Mật khẩu mới phải có ít nhất 4 ký tự")

    conn = get_user_connection()
    c = conn.cursor()
    try:
        target = c.execute("SELECT * FROM users WHERE id = ?", (target_user_id,)).fetchone()
        if not target:
            raise ValueError("Không tìm thấy tài khoản người dùng")

        salt = secrets.token_hex(16)
        pw_hash = hash_password(new_password, salt)
        c.execute("UPDATE users SET password_hash = ?, salt = ? WHERE id = ?", (pw_hash, salt, target_user_id))
        c.execute("DELETE FROM sessions WHERE user_id = ?", (target_user_id,))
        conn.commit()
        return True
    finally:
        conn.close()


def admin_delete_user(admin_user_id: int, target_user_id: int):
    if admin_user_id == target_user_id:
        raise ValueError("Không thể tự xóa tài khoản của chính mình")

    conn = get_user_connection()
    c = conn.cursor()
    try:
        target = c.execute("SELECT * FROM users WHERE id = ?", (target_user_id,)).fetchone()
        if not target:
            raise ValueError("Không tìm thấy tài khoản người dùng")

        c.execute("DELETE FROM sessions WHERE user_id = ?", (target_user_id,))
        c.execute("PRAGMA table_info(vocab_words)")
        has_user_id = any(col["name"] == "user_id" for col in c.fetchall())
        if has_user_id:
            c.execute("DELETE FROM vocab_words WHERE user_id = ?", (target_user_id,))
        c.execute("DELETE FROM users WHERE id = ?", (target_user_id,))
        conn.commit()
        return True
    finally:
        conn.close()


def admin_get_system_stats():
    conn = get_user_connection()
    c = conn.cursor()
    try:
        total_users = c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        total_admins = c.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'").fetchone()[0]
        total_active_sessions = c.execute("SELECT COUNT(*) FROM sessions WHERE expires_at > ?", (datetime.now(timezone.utc).isoformat(),)).fetchone()[0]
        total_vocab = c.execute("SELECT COUNT(*) FROM vocab_words").fetchone()[0]
        custom_dict_count = c.execute("SELECT COUNT(*) FROM custom_dict").fetchone()[0]
    finally:
        conn.close()

    dict_conn = get_dict_connection()
    try:
        dict_count = dict_conn.execute("SELECT COUNT(*) FROM av").fetchone()[0]
    except Exception:
        dict_count = 0
    finally:
        dict_conn.close()

    return {
        "total_users": total_users,
        "total_admins": total_admins,
        "total_active_sessions": total_active_sessions,
        "total_vocab_words": total_vocab,
        "total_dict_words": dict_count + custom_dict_count,
        "custom_dict_words": custom_dict_count
    }


def admin_import_dictionary_entries(entries: list, admin_user_id: int = 1):
    """Import or update words in the shared custom_dict table."""
    if not entries:
        return {"imported": 0, "total_custom_dict": 0}

    conn = get_user_connection()
    c = conn.cursor()
    now_iso = datetime.now(timezone.utc).isoformat()
    imported = 0
    try:
        for item in entries:
            word = (item.get("word") or "").strip().lower()
            desc = (item.get("description") or item.get("meaning") or "").strip()
            pron = (item.get("pronounce") or "").strip()
            html = (item.get("html") or "").strip()
            if not word or not desc:
                continue
            c.execute("""
                INSERT INTO custom_dict (word, pronounce, description, html, added_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(word) DO UPDATE SET
                    pronounce = CASE WHEN excluded.pronounce != '' THEN excluded.pronounce ELSE custom_dict.pronounce END,
                    description = excluded.description,
                    html = CASE WHEN excluded.html != '' THEN excluded.html ELSE custom_dict.html END
            """, (word, pron, desc, html, admin_user_id, now_iso))
            imported += 1
        conn.commit()
        total_custom = c.execute("SELECT COUNT(*) FROM custom_dict").fetchone()[0]
        return {"imported": imported, "total_custom_dict": total_custom}
    finally:
        conn.close()


def lookup_in_dict(word: str):
    """
    Look up a single word in custom_dict (admin-uploaded) first, then dict_hh.db.
    Returns dict with word, pronounce, description, html, or None if not found.
    """
    clean_word = word.strip()
    if not clean_word:
        return None

    # 1. Check custom_dict in user_data.db first
    uconn = get_user_connection()
    try:
        crow = uconn.execute(
            "SELECT word, pronounce, description, html FROM custom_dict WHERE word = ? COLLATE NOCASE LIMIT 1",
            (clean_word,)
        ).fetchone()
        if crow and (crow["description"] or "").strip():
            return {
                "word": crow["word"].strip(),
                "pronounce": (crow["pronounce"] or "").strip(),
                "description": (crow["description"] or "").strip(),
                "html": (crow["html"] or "").strip(),
            }
    except sqlite3.Error:
        pass
    finally:
        uconn.close()

    # 2. Fallback to dict_hh.db

    conn = get_dict_connection()
    c = conn.cursor()
    try:
        table = c.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND lower(name)=lower('av')"
        ).fetchone()
        if not table:
            return None

        # Case insensitive exact match
        row = c.execute(
            "SELECT word, pronounce, description, html FROM av WHERE word = ? COLLATE NOCASE LIMIT 1",
            (clean_word,)
        ).fetchone()

        if not row:
            # Try lowercased match with TRIM
            row = c.execute(
                "SELECT word, pronounce, description, html FROM av WHERE LOWER(TRIM(word)) = ? LIMIT 1",
                (clean_word.lower(),)
            ).fetchone()

        if row:
            return {
                "word": row["word"].strip(),
                "pronounce": (row["pronounce"] or "").strip(),
                "description": (row["description"] or "").strip(),
                "html": (row["html"] or "").strip(),
            }
        return None
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def _has_user_id_column(cursor) -> bool:
    try:
        cursor.execute("PRAGMA table_info(vocab_words)")
        return any(col["name"] == "user_id" for col in cursor.fetchall())
    except Exception:
        return False


def get_all_vocab(search: str = "", status: str = "all", user_id: int = 1):
    """Fetch words with filtering and sorting for a specific user."""
    conn = get_user_connection()
    c = conn.cursor()
    has_uid = _has_user_id_column(c)

    query = "SELECT * FROM vocab_words WHERE 1=1"
    params = []

    if has_uid and user_id is not None:
        query += " AND (user_id = ? OR user_id IS NULL)"
        params.append(user_id)

    if search:
        query += " AND (word LIKE ? OR meaning LIKE ?)"
        pattern = f"%{search.strip()}%"
        params.extend([pattern, pattern])

    if status and status != "all":
        now_iso = datetime.now(timezone.utc).isoformat()
        if status == "due":
            query += " AND status IN ('new', 'learning') AND next_review <= ?"
            params.append(now_iso)
        else:
            if status not in {"new", "learning", "mastered"}:
                raise ValueError("Trạng thái từ vựng không hợp lệ")
            query += " AND status = ?"
            params.append(status)

    query += " ORDER BY id DESC"
    rows = c.execute(query, params).fetchall()
    conn.close()

    result = []
    for r in rows:
        d = dict(r)
        d["synonyms"] = json.loads(d["synonyms"]) if d["synonyms"] else []
        d["antonyms"] = json.loads(d["antonyms"]) if d["antonyms"] else []
        result.append(d)
    return result


def get_vocab_by_id(vocab_id: int, user_id: int = None):
    conn = get_user_connection()
    c = conn.cursor()
    has_uid = _has_user_id_column(c)

    if has_uid and user_id is not None:
        row = c.execute("SELECT * FROM vocab_words WHERE id = ? AND (user_id = ? OR user_id IS NULL)", (vocab_id, user_id)).fetchone()
    else:
        row = c.execute("SELECT * FROM vocab_words WHERE id = ?", (vocab_id,)).fetchone()
    conn.close()
    if not row:
        return None
    d = dict(row)
    d["synonyms"] = json.loads(d["synonyms"]) if d["synonyms"] else []
    d["antonyms"] = json.loads(d["antonyms"]) if d["antonyms"] else []
    return d


def get_vocab_by_word(word: str, user_id: int = 1):
    conn = get_user_connection()
    c = conn.cursor()
    has_uid = _has_user_id_column(c)

    if has_uid and user_id is not None:
        row = c.execute("SELECT * FROM vocab_words WHERE LOWER(word) = ? AND (user_id = ? OR user_id IS NULL)", (word.strip().lower(), user_id)).fetchone()
    else:
        row = c.execute("SELECT * FROM vocab_words WHERE LOWER(word) = ?", (word.strip().lower(),)).fetchone()
    conn.close()
    if not row:
        return None
    d = dict(row)
    d["synonyms"] = json.loads(d["synonyms"]) if d["synonyms"] else []
    d["antonyms"] = json.loads(d["antonyms"]) if d["antonyms"] else []
    return d


def set_vocab_mastery(vocab_id: int, mastered: bool, user_id: int = None):
    conn = get_user_connection()
    try:
        c = conn.cursor()
        has_uid = _has_user_id_column(c)
        if has_uid and user_id is not None:
            row = c.execute("SELECT status, interval FROM vocab_words WHERE id = ? AND (user_id = ? OR user_id IS NULL)", (vocab_id, user_id)).fetchone()
        else:
            row = c.execute("SELECT status, interval FROM vocab_words WHERE id = ?", (vocab_id,)).fetchone()
        if not row:
            return False

        now = datetime.now(timezone.utc)
        if mastered:
            next_review = (now + timedelta(days=max(1, row["interval"] or 1))).isoformat()
            status = "mastered"
        else:
            next_review = now.isoformat()
            status = "learning"

        c.execute(
            "UPDATE vocab_words SET status = ?, next_review = ? WHERE id = ?",
            (status, next_review, vocab_id)
        )
        conn.commit()
        return True
    finally:
        conn.close()


def add_or_update_vocab(word: str, meaning: str, pronounce: str = "", example: str = "",
                        synonyms: list = None, antonyms: list = None, initial_delay_seconds: int = 10,
                        user_id: int = 1):
    """Add new word or update existing one for a specific user."""
    word = word.strip().lower()
    if not word or not meaning:
        raise ValueError("Từ vựng và Nghĩa không được để trống")

    syn_json = json.dumps(synonyms or [], ensure_ascii=False)
    ant_json = json.dumps(antonyms or [], ensure_ascii=False)
    now = datetime.now(timezone.utc)
    next_review = (now + timedelta(seconds=max(0, initial_delay_seconds))).isoformat()
    now_iso = now.isoformat()

    conn = get_user_connection()
    c = conn.cursor()
    has_uid = _has_user_id_column(c)

    try:
        if has_uid and user_id is not None:
            existing = c.execute("SELECT id FROM vocab_words WHERE LOWER(word) = ? AND (user_id = ? OR user_id IS NULL)", (word.lower(), user_id)).fetchone()
        else:
            existing = c.execute("SELECT id FROM vocab_words WHERE LOWER(word) = ?", (word.lower(),)).fetchone()

        if existing:
            c.execute("""
            UPDATE vocab_words
            SET meaning = ?, pronounce = ?, example = ?, synonyms = ?, antonyms = ?
            WHERE id = ?
            """, (meaning, pronounce, example, syn_json, ant_json, existing["id"]))
            vocab_id = existing["id"]
        else:
            if has_uid and user_id is not None:
                c.execute("""
                INSERT INTO vocab_words (
                    word, meaning, pronounce, example, synonyms, antonyms,
                    status, repetition, interval, ease_factor, next_review, created_at, user_id
                ) VALUES (?, ?, ?, ?, ?, ?, 'new', 0, 1, 2.5, ?, ?, ?)
                """, (word, meaning, pronounce, example, syn_json, ant_json, next_review, now_iso, user_id))
            else:
                c.execute("""
                INSERT INTO vocab_words (
                    word, meaning, pronounce, example, synonyms, antonyms,
                    status, repetition, interval, ease_factor, next_review, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'new', 0, 1, 2.5, ?, ?)
                """, (word, meaning, pronounce, example, syn_json, ant_json, next_review, now_iso))
            vocab_id = c.lastrowid
        conn.commit()
        if not existing:
            # Award +10 XP for discovering and adding a new word
            add_xp(10, user_id=user_id)
        return vocab_id
    finally:
        conn.close()


def update_vocab(vocab_id: int, meaning: str, pronounce: str, example: str, synonyms: list, antonyms: list, user_id: int = None):
    syn_json = json.dumps(synonyms or [], ensure_ascii=False)
    ant_json = json.dumps(antonyms or [], ensure_ascii=False)

    conn = get_user_connection()
    c = conn.cursor()
    has_uid = _has_user_id_column(c)

    if has_uid and user_id is not None:
        c.execute("""
        UPDATE vocab_words
        SET meaning = ?, pronounce = ?, example = ?, synonyms = ?, antonyms = ?
        WHERE id = ? AND (user_id = ? OR user_id IS NULL)
        """, (meaning, pronounce, example, syn_json, ant_json, vocab_id, user_id))
    else:
        c.execute("""
        UPDATE vocab_words
        SET meaning = ?, pronounce = ?, example = ?, synonyms = ?, antonyms = ?
        WHERE id = ?
        """, (meaning, pronounce, example, syn_json, ant_json, vocab_id))
    conn.commit()
    conn.close()


def delete_vocab(vocab_id: int, user_id: int = None):
    conn = get_user_connection()
    c = conn.cursor()
    has_uid = _has_user_id_column(c)

    if has_uid and user_id is not None:
        c.execute("DELETE FROM vocab_words WHERE id = ? AND (user_id = ? OR user_id IS NULL)", (vocab_id, user_id))
    else:
        c.execute("DELETE FROM vocab_words WHERE id = ?", (vocab_id,))
    conn.commit()
    conn.close()


def get_due_vocab(user_id: int = 1):
    """Retrieve mastered words due for the mandatory retention check for a user."""
    now_iso = datetime.now(timezone.utc).isoformat()
    conn = get_user_connection()
    c = conn.cursor()
    has_uid = _has_user_id_column(c)

    query = "SELECT * FROM vocab_words WHERE status = 'mastered' AND next_review <= ?"
    params = [now_iso]
    if has_uid and user_id is not None:
        query += " AND (user_id = ? OR user_id IS NULL)"
        params.append(user_id)
    query += " ORDER BY next_review ASC"

    rows = c.execute(query, params).fetchall()
    conn.close()

    result = []
    for r in rows:
        d = dict(r)
        d["synonyms"] = json.loads(d["synonyms"]) if d["synonyms"] else []
        d["antonyms"] = json.loads(d["antonyms"]) if d["antonyms"] else []
        result.append(d)
    return result


def process_sm2_review(vocab_id: int, is_correct: bool, used_hint: bool = False, cycle_multiplier: int = 60, user_id: int = 1):
    """
    Process review with SM-2 spaced repetition logic.
    - If incorrect or used hint: reset repetition to 0, interval = 2 minutes, ease factor lowered.
    - If correct without hint: increment repetition, calculate next interval via SM-2.
    """
    conn = get_user_connection()
    c = conn.cursor()
    row = c.execute("SELECT * FROM vocab_words WHERE id = ?", (vocab_id,)).fetchone()
    if not row:
        conn.close()
        return None

    rep = row["repetition"]
    interval = row["interval"]
    ef = row["ease_factor"]
    rev_count = row["review_count"] + 1
    corr_count = row["correct_count"] + (1 if is_correct and not used_hint else 0)

    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()

    if not is_correct or used_hint:
        # Penalize: Reset repetition, set 2 minutes review delay
        new_rep = 0
        new_interval = 2  # 2 minutes
        new_ef = max(1.3, ef - 0.2)
        next_review = (now + timedelta(minutes=2)).isoformat()
        status = "learning"
    else:
        # Successful recall without hint
        new_rep = rep + 1
        if new_rep == 1:
            step_factor = 1
        elif new_rep == 2:
            step_factor = 3
        else:
            step_factor = round(interval * ef)

        new_interval = max(1, step_factor)
        # SM-2 EF adjustment: grade assumed 5 if flawless
        new_ef = min(2.8, max(1.3, ef + 0.1))

        # Time calculation: base step scales by user's chosen cycle
        if cycle_multiplier <= 10:
            delay_seconds = new_interval * 15
        elif cycle_multiplier <= 60:
            delay_seconds = new_interval * 60
        else:
            delay_seconds = new_interval * cycle_multiplier

        next_review = (now + timedelta(seconds=delay_seconds)).isoformat()
        status = "mastered" if row["status"] == "mastered" else "learning"
        # Award +20 XP for successful recall
        add_xp(20, user_id=user_id)

    c.execute("""
    UPDATE vocab_words
    SET repetition = ?, interval = ?, ease_factor = ?, next_review = ?,
        status = ?, last_reviewed = ?, review_count = ?, correct_count = ?
    WHERE id = ?
    """, (new_rep, new_interval, new_ef, next_review, status, now_iso, rev_count, corr_count, vocab_id))
    conn.commit()

    updated = c.execute("SELECT * FROM vocab_words WHERE id = ?", (vocab_id,)).fetchone()
    conn.close()

    d = dict(updated)
    d["synonyms"] = json.loads(d["synonyms"]) if d["synonyms"] else []
    d["antonyms"] = json.loads(d["antonyms"]) if d["antonyms"] else []
    return d


def process_flashcard_review(vocab_id: int, quality: str, user_id: int = 1):
    """
    Process flashcard review with Anki-style 4-button SM-2 quality grades.
    quality: 'again' | 'hard' | 'good' | 'easy'
      - again (0): Forgot -> review in 1 minute, reset repetition
      - hard  (1): Barely recalled -> review in 12 hours, EF slightly lowered
      - good  (2): Correct recall -> review in 1-3 days based on SM-2
      - easy  (3): Instant recall -> review in 7+ days, EF boosted
    """
    conn = get_user_connection()
    c = conn.cursor()
    row = c.execute("SELECT * FROM vocab_words WHERE id = ?", (vocab_id,)).fetchone()
    if not row:
        conn.close()
        return None

    rep = row["repetition"]
    interval = row["interval"]  # in days
    ef = row["ease_factor"]
    rev_count = row["review_count"] + 1

    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()

    xp_earned = 0

    if quality == "again":
        new_rep = 0
        new_interval = 1
        new_ef = max(1.3, ef - 0.2)
        next_review = (now + timedelta(minutes=1)).isoformat()
        status = "learning"
        corr_delta = 0
    elif quality == "hard":
        new_rep = rep + 1
        new_interval = max(1, round(interval * 1.2))
        new_ef = max(1.3, ef - 0.15)
        next_review = (now + timedelta(hours=12)).isoformat()
        status = "learning"
        corr_delta = 1
        xp_earned = 5
    elif quality == "good":
        new_rep = rep + 1
        if new_rep == 1:
            new_interval = 1
        elif new_rep == 2:
            new_interval = 3
        else:
            new_interval = max(1, round(interval * ef))
        new_ef = max(1.3, ef + 0.0)
        next_review = (now + timedelta(days=new_interval)).isoformat()
        status = "learning"
        corr_delta = 1
        xp_earned = 15
    else:  # easy
        new_rep = rep + 1
        if new_rep <= 2:
            new_interval = 7
        else:
            new_interval = max(7, round(interval * ef * 1.5))
        new_ef = min(2.8, ef + 0.15)
        next_review = (now + timedelta(days=new_interval)).isoformat()
        status = "learning"
        corr_delta = 1
        xp_earned = 25

    corr_count = row["correct_count"] + corr_delta

    c.execute("""
    UPDATE vocab_words
    SET repetition = ?, interval = ?, ease_factor = ?, next_review = ?,
        status = ?, last_reviewed = ?, review_count = ?, correct_count = ?
    WHERE id = ?
    """, (new_rep, new_interval, new_ef, next_review, status, now_iso, rev_count, corr_count, vocab_id))
    conn.commit()

    updated = c.execute("SELECT * FROM vocab_words WHERE id = ?", (vocab_id,)).fetchone()
    conn.close()

    # Award XP
    if xp_earned > 0:
        add_xp(xp_earned, user_id=user_id)

    d = dict(updated)
    d["synonyms"] = json.loads(d["synonyms"]) if d["synonyms"] else []
    d["antonyms"] = json.loads(d["antonyms"]) if d["antonyms"] else []
    d["xp_earned"] = xp_earned
    return d


def get_flashcard_deck(mode: str = "due", limit: int = 20, user_id: int = 1):
    """Get a deck of flashcards for a study session for a specific user."""
    now_iso = datetime.now(timezone.utc).isoformat()
    conn = get_user_connection()
    c = conn.cursor()
    has_uid = _has_user_id_column(c)

    user_clause = " AND (user_id = ? OR user_id IS NULL)" if (has_uid and user_id is not None) else ""
    if mode == "due":
        sql = (
            f"SELECT * FROM vocab_words WHERE status IN ('new', 'learning') AND next_review <= ?{user_clause} "
            "ORDER BY next_review ASC LIMIT ?"
        )
        params = [now_iso, user_id, limit] if user_clause else [now_iso, limit]
    else:
        sql = f"SELECT * FROM vocab_words WHERE 1=1{user_clause} ORDER BY RANDOM() LIMIT ?"
        params = [user_id, limit] if user_clause else [limit]

    rows = c.execute(sql, params).fetchall()
    conn.close()

    result = []
    for r in rows:
        d = dict(r)
        d["synonyms"] = json.loads(d["synonyms"]) if d["synonyms"] else []
        d["antonyms"] = json.loads(d["antonyms"]) if d["antonyms"] else []
        result.append(d)
    return result


def get_mastered_vocab(user_id: int = 1):
    """Retrieve every manually mastered word for retention check for a specific user."""
    conn = get_user_connection()
    try:
        c = conn.cursor()
        has_uid = _has_user_id_column(c)

        query = "SELECT * FROM vocab_words WHERE status = 'mastered'"
        params = []
        if has_uid and user_id is not None:
            query += " AND (user_id = ? OR user_id IS NULL)"
            params.append(user_id)
        query += " ORDER BY RANDOM()"

        rows = c.execute(query, params).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["synonyms"] = json.loads(item["synonyms"]) if item["synonyms"] else []
            item["antonyms"] = json.loads(item["antonyms"]) if item["antonyms"] else []
            result.append(item)
        return result
    finally:
        conn.close()


def get_stats(user_id: int = 1):
    """Retrieve summary counts for dashboard for a specific user."""
    now_iso = datetime.now(timezone.utc).isoformat()
    conn = get_user_connection()
    c = conn.cursor()
    has_uid = _has_user_id_column(c)

    user_clause = " AND (user_id = ? OR user_id IS NULL)" if (has_uid and user_id is not None) else ""
    params = [user_id] if user_clause else []

    total = c.execute(f"SELECT COUNT(*) FROM vocab_words WHERE 1=1{user_clause}", params).fetchone()[0]
    mastered = c.execute(f"SELECT COUNT(*) FROM vocab_words WHERE status = 'mastered'{user_clause}", params).fetchone()[0]
    learning = c.execute(f"SELECT COUNT(*) FROM vocab_words WHERE status = 'learning'{user_clause}", params).fetchone()[0]
    new = c.execute(f"SELECT COUNT(*) FROM vocab_words WHERE status = 'new'{user_clause}", params).fetchone()[0]

    due_params = [now_iso] + params
    due = c.execute(
        f"SELECT COUNT(*) FROM vocab_words WHERE status IN ('new', 'learning') AND next_review <= ?{user_clause}",
        due_params
    ).fetchone()[0]
    mastered_due = c.execute(
        f"SELECT COUNT(*) FROM vocab_words WHERE status = 'mastered' AND next_review <= ?{user_clause}",
        due_params
    ).fetchone()[0]
    conn.close()
    return {
        "total": total,
        "new": new,
        "mastered": mastered,
        "learning": learning,
        "due": due,
        "mastered_due": mastered_due
    }


def get_setting(key: str, default: str = ""):
    conn = get_user_connection()
    c = conn.cursor()
    row = c.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    conn.close()
    return row["value"] if row else default


def set_setting(key: str, value: str):
    conn = get_user_connection()
    c = conn.cursor()
    c.execute("INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, ?)", (key, value))
    conn.commit()
    conn.close()


def get_gamification(user_id: int = 1):
    """Retrieve XP, Level, Streak, and Check-in state for a given user."""
    conn = get_user_connection()
    c = conn.cursor()
    try:
        user_row = c.execute("SELECT xp, streak, last_checkin FROM users WHERE id = ?", (user_id,)).fetchone()
        if user_row:
            xp = int(user_row["xp"] or 0)
            streak = int(user_row["streak"] or 1)
            last_checkin = user_row["last_checkin"] or ""
        else:
            xp = int(get_setting("user_xp", "50"))
            streak = int(get_setting("user_streak", "1"))
            last_checkin = get_setting("last_checkin", "")
    finally:
        conn.close()

    lock_enabled = get_setting("lock_enabled", "0") == "1"
    today_str = datetime.now().strftime("%Y-%m-%d")
    checked_in_today = (last_checkin == today_str)

    # 100 XP per level
    level = (xp // 100) + 1
    xp_in_level = xp % 100
    xp_needed = 100

    return {
        "xp": xp,
        "level": level,
        "streak": streak,
        "checked_in_today": checked_in_today,
        "xp_in_level": xp_in_level,
        "xp_needed": xp_needed,
        "lock_enabled": lock_enabled
    }


def add_xp(amount: int, user_id: int = 1):
    """Add XP to user profile and return new gamification state."""
    conn = get_user_connection()
    c = conn.cursor()
    try:
        user_row = c.execute("SELECT xp FROM users WHERE id = ?", (user_id,)).fetchone()
        if user_row:
            current_xp = int(user_row["xp"] or 0)
            new_xp = max(0, current_xp + amount)
            c.execute("UPDATE users SET xp = ? WHERE id = ?", (new_xp, user_id))
            conn.commit()
        else:
            current_xp = int(get_setting("user_xp", "50"))
            new_xp = max(0, current_xp + amount)
            set_setting("user_xp", str(new_xp))
    finally:
        conn.close()
    return get_gamification(user_id)


def check_in_today(user_id: int = 1):
    """Perform daily check-in: +50 XP and increment streak if eligible for a user."""
    today = datetime.now().date()
    today_str = today.strftime("%Y-%m-%d")

    conn = get_user_connection()
    c = conn.cursor()
    try:
        user_row = c.execute("SELECT xp, streak, last_checkin FROM users WHERE id = ?", (user_id,)).fetchone()
        if user_row:
            last_checkin_str = user_row["last_checkin"] or ""
            current_streak = int(user_row["streak"] or 1)
            current_xp = int(user_row["xp"] or 0)

            if last_checkin_str == today_str:
                return {"success": False, "message": "Bạn đã điểm danh hôm nay rồi!", "gamification": get_gamification(user_id)}

            if last_checkin_str:
                try:
                    last_date = datetime.strptime(last_checkin_str, "%Y-%m-%d").date()
                    diff_days = (today - last_date).days
                    if diff_days == 1:
                        current_streak += 1
                    elif diff_days > 1:
                        current_streak = 1
                except Exception:
                    current_streak = 1
            else:
                current_streak = 1

            new_xp = current_xp + 50
            c.execute("UPDATE users SET streak = ?, last_checkin = ?, xp = ? WHERE id = ?", (current_streak, today_str, new_xp, user_id))
            conn.commit()
            return {
                "success": True,
                "message": f"Điểm danh thành công! +50 XP, Chuỗi streak: {current_streak} ngày 🔥",
                "gamification": get_gamification(user_id)
            }
        else:
            last_checkin_str = get_setting("last_checkin", "")
            if last_checkin_str == today_str:
                return {"success": False, "message": "Bạn đã điểm danh hôm nay rồi!", "gamification": get_gamification(user_id)}

            current_streak = int(get_setting("user_streak", "1"))
            if last_checkin_str:
                try:
                    last_date = datetime.strptime(last_checkin_str, "%Y-%m-%d").date()
                    diff_days = (today - last_date).days
                    if diff_days == 1:
                        current_streak += 1
                    elif diff_days > 1:
                        current_streak = 1
                except Exception:
                    current_streak = 1
            else:
                current_streak = 1

            set_setting("user_streak", str(current_streak))
            set_setting("last_checkin", today_str)
            add_xp(50, user_id=user_id)

            return {
                "success": True,
                "message": f"Điểm danh thành công! +50 XP, Chuỗi streak: {current_streak} ngày 🔥",
                "gamification": get_gamification(user_id)
            }
    finally:
        conn.close()
