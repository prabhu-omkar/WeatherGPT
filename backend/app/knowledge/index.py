"""Text knowledge index (SQLite FTS5, BM25 ranking).

Content markdown files in backend/content/ are split into one document per
"## " section. Front-matter-ish first line `<!-- kind: glossary; source: ... -->`
sets kind and source for the file.
"""
from __future__ import annotations

import re
import time

from ..config import BACKEND_DIR
from ..db import session

CONTENT_DIR = BACKEND_DIR / "content"
_META = re.compile(r"<!--\s*(.*?)\s*-->", re.S)
_WORD = re.compile(r"[\wऀ-෿]+", re.U)  # keeps Devanagari/Kannada letters

STOPWORDS = {
    "the", "a", "an", "is", "are", "what", "why", "how", "does", "do", "of", "in", "on", "for",
    "to", "and", "or", "me", "tell", "about", "explain", "it", "this", "that", "will", "be", "my",
}


def upsert_document(*, doc_key: str, kind: str, title: str, text: str, source: str,
                    state: str | None = None, districts: str | None = None, valid_from: int | None = None,
                    valid_to: int | None = None, url: str | None = None) -> None:
    with session() as conn:
        conn.execute(
            """INSERT INTO documents (doc_key, kind, title, text, state, districts, valid_from, valid_to,
                                      source, url, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(doc_key) DO UPDATE SET kind=excluded.kind, title=excluded.title,
                 text=excluded.text, state=excluded.state, districts=excluded.districts,
                 valid_from=excluded.valid_from, valid_to=excluded.valid_to, source=excluded.source,
                 url=excluded.url, updated_at=excluded.updated_at""",
            (doc_key, kind, title, text, state, districts, valid_from, valid_to, source, url, int(time.time())))


def prune_expired() -> None:
    with session() as conn:
        conn.execute("DELETE FROM documents WHERE valid_to IS NOT NULL AND valid_to < ?",
                     (int(time.time()) - 86400,))


def load_content_dir() -> int:
    n = 0
    for path in sorted(CONTENT_DIR.glob("*.md")):
        raw = path.read_text(encoding="utf-8")
        meta = {}
        m = _META.match(raw.strip())
        if m:
            for pair in m.group(1).split(";"):
                if ":" in pair:
                    k, v = pair.split(":", 1)
                    meta[k.strip()] = v.strip()
        kind = meta.get("kind", "glossary")
        source = meta.get("source", f"WeatherGPT knowledge base ({path.name})")
        sections = re.split(r"^## +", raw, flags=re.M)[1:]
        for sec in sections:
            title, _, body = sec.partition("\n")
            body = body.strip()
            if not body:
                continue
            slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
            upsert_document(doc_key=f"{path.stem}:{slug}", kind=kind, title=title.strip(), text=body,
                            source=source)
            n += 1
    return n


def _fts_query(text: str) -> str:
    terms = [w.lower() for w in _WORD.findall(text) if w.lower() not in STOPWORDS and len(w) > 1]
    # quote every term so FTS5 syntax characters in user text can't break the query
    return " OR ".join(f'"{t}"' for t in dict.fromkeys(terms))


def search(query: str, kinds: list[str] | None = None, state: str | None = None, limit: int = 4) -> list[dict]:
    q = _fts_query(query)
    if not q:
        return []
    now = int(time.time())
    sql = """SELECT d.id, d.doc_key, d.kind, d.title, d.text, d.state, d.source, d.url, d.valid_from,
                    d.valid_to, bm25(documents_fts, 3.0, 1.0) AS score
             FROM documents_fts JOIN documents d ON d.id = documents_fts.rowid
             WHERE documents_fts MATCH ? AND (d.valid_to IS NULL OR d.valid_to >= ?)"""
    args: list = [q, now]
    if kinds:
        sql += f" AND d.kind IN ({','.join('?' * len(kinds))})"
        args += kinds
    if state:
        sql += " AND (d.state IS NULL OR d.state LIKE ?)"
        args.append(f"%{state}%")
    sql += " ORDER BY score LIMIT ?"
    args.append(limit)
    with session() as conn:
        rows = conn.execute(sql, args).fetchall()
    return [dict(r) for r in rows]
