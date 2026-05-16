# SQLite Database for Semantic Cache
import os
import sqlite3
from contextlib import contextmanager

DB_PATH = os.path.join(os.getcwd(), "rupeeflow.db")


def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS semantic_cache (
                raw_description TEXT PRIMARY KEY,
                clean_name TEXT,
                category TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS header_mapping_cache (
                header_string TEXT PRIMARY KEY,
                mapping_json TEXT
            )
        """)
        conn.commit()


@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH)
    try:
        yield conn
    finally:
        conn.close()


def get_cached_mapping(raw_description: str):
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT clean_name, category FROM semantic_cache WHERE raw_description = ?",
            (raw_description,),
        )
        return cursor.fetchone()


def save_mapping(raw_description: str, clean_name: str, category: str):
    with get_db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO semantic_cache (raw_description, clean_name, category) VALUES (?, ?, ?)",
            (raw_description, clean_name, category),
        )
        conn.commit()


def clear_semantic_cache():
    with get_db() as conn:
        conn.execute("DELETE FROM semantic_cache")
        conn.commit()


def get_header_mapping(header_string: str):
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT mapping_json FROM header_mapping_cache WHERE header_string = ?",
            (header_string,),
        )
        res = cursor.fetchone()
        return res[0] if res else None


def save_header_mapping(header_string: str, mapping_json: str):
    with get_db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO header_mapping_cache (header_string, mapping_json) VALUES (?, ?)",
            (header_string, mapping_json),
        )
        conn.commit()
