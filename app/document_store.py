import os
import sqlite3
import json
import uuid
from typing import List, Dict, Optional
from datetime import datetime
from contextlib import contextmanager
DOC_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'documents.db')
@contextmanager
def _get_db():
    conn = sqlite3.connect(DOC_DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
def init_database():
    with _get_db() as db:
        db.execute('''CREATE TABLE IF NOT EXISTS documents (id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '未命名文档', markdown_content TEXT, html_content TEXT, original_image_path TEXT, stickers_json TEXT, metadata_json TEXT DEFAULT '{}', tags TEXT DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL)''')
        db.execute('''CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(id, title, content, tags, tokenize='unicode61')''')
        db.execute('''CREATE TABLE IF NOT EXISTS stickers (id TEXT PRIMARY KEY, document_id TEXT NOT NULL, filename TEXT, path TEXT, label TEXT, position_json TEXT, created_at TEXT NOT NULL, FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE)''')
        db.execute('CREATE INDEX IF NOT EXISTS idx_documents_created ON documents(created_at)')
        db.execute('CREATE INDEX IF NOT EXISTS idx_stickers_doc ON stickers(document_id)')
def save_document(title, markdown_content, html_content='', original_image_path='', stickers=None, metadata=None, tags='', doc_id=None):
    if stickers is None:
        stickers = []
    if metadata is None:
        metadata = {}
    if doc_id is None:
        doc_id = uuid.uuid4().hex
    now = datetime.now().isoformat()
    stickers_json = json.dumps(stickers, ensure_ascii=False)
    metadata_json = json.dumps(metadata, ensure_ascii=False)
    with _get_db() as db:
        existing = db.execute('SELECT id FROM documents WHERE id = ?', (doc_id,)).fetchone()
        if existing:
            db.execute('''UPDATE documents SET title=?, markdown_content=?, html_content=?, original_image_path=?, stickers_json=?, metadata_json=?, tags=?, updated_at=? WHERE id=?''', (title, markdown_content, html_content, original_image_path, stickers_json, metadata_json, tags, now, doc_id))
            db.execute('DELETE FROM documents_fts WHERE id = ?', (doc_id,))
        else:
            db.execute('''INSERT INTO documents (id, title, markdown_content, html_content, original_image_path, stickers_json, metadata_json, tags, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''', (doc_id, title, markdown_content, html_content, original_image_path, stickers_json, metadata_json, tags, now, now))
        full_text = f'{title} {markdown_content} {tags}'
        db.execute('INSERT INTO documents_fts (id, title, content, tags) VALUES (?, ?, ?, ?)', (doc_id, title, full_text, tags))
        db.execute('DELETE FROM stickers WHERE document_id = ?', (doc_id,))
        for sticker in stickers:
            sid = uuid.uuid4().hex[:12]
            db.execute('''INSERT INTO stickers (id, document_id, filename, path, label, position_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)''', (sid, doc_id, sticker.get('filename', ''), sticker.get('path', ''), sticker.get('label', ''), json.dumps(sticker.get('bbox', []), ensure_ascii=False), now))
    return doc_id
def _get_doc_helper(db, doc_id):
    row = db.execute('SELECT * FROM documents WHERE id = ?', (doc_id,)).fetchone()
    if row is None:
        return None
    d = dict(row)
    d['stickers'] = json.loads(d.get('stickers_json', '[]'))
    d['metadata'] = json.loads(d.get('metadata_json', '{}'))
    return d
def list_documents(limit=50, offset=0):
    with _get_db() as db:
        rows = db.execute('SELECT id, title, tags, created_at, updated_at FROM documents ORDER BY created_at DESC LIMIT ? OFFSET ?', (limit, offset)).fetchall()
        return [dict(r) for r in rows]
def get_document(doc_id):
    with _get_db() as db:
        return _get_doc_helper(db, doc_id)
def delete_document(doc_id):
    with _get_db() as db:
        doc = db.execute('SELECT id FROM documents WHERE id = ?', (doc_id,)).fetchone()
        if doc is None:
            return False
        db.execute('DELETE FROM stickers WHERE document_id = ?', (doc_id,))
        db.execute('DELETE FROM documents_fts WHERE id = ?', (doc_id,))
        db.execute('DELETE FROM documents WHERE id = ?', (doc_id,))
        return True
def search_by_tags(tags, limit=50):
    tag_list = [t.strip() for t in tags.split(',') if t.strip()]
    if not tag_list:
        return list_documents(limit=limit)
    with _get_db() as db:
        conditions = ' OR '.join(['tags LIKE ?' for _ in tag_list])
        params = [f'%{t}%' for t in tag_list]
        rows = db.execute(f'SELECT id, title, tags, created_at, updated_at FROM documents WHERE {conditions} ORDER BY created_at DESC LIMIT ?', params + [limit]).fetchall()
        return [dict(r) for r in rows]
def fts_search(query, limit=20):
    with _get_db() as db:
        try:
            rows = db.execute('SELECT d.id, d.title, d.tags, d.created_at, d.updated_at FROM documents_fts fts JOIN documents d ON fts.id = d.id WHERE documents_fts MATCH ? ORDER BY rank LIMIT ?', (query, limit)).fetchall()
        except sqlite3.OperationalError:
            rows = db.execute('SELECT id, title, tags, created_at, updated_at FROM documents WHERE title LIKE ? OR tags LIKE ? ORDER BY created_at DESC LIMIT ?', (f'%{query}%', f'%{query}%', limit)).fetchall()
        return [dict(r) for r in rows]
def get_search_preview(doc_id, keyword='', context_lines=3):
    doc = get_document(doc_id)
    if doc is None:
        return ''
    content = doc.get('markdown_content', '')
    if not keyword:
        return content[:200] + ('...' if len(content) > 200 else '')
    idx = content.lower().find(keyword.lower())
    if idx < 0:
        return content[:200] + ('...' if len(content) > 200 else '')
    lines = content.split('\n')
    for i, line in enumerate(lines):
        if keyword.lower() in line.lower():
            start = max(0, i - context_lines)
            end = min(len(lines), i + context_lines + 1)
            preview = '\n'.join(lines[start:end])
            return f'...{preview}...'
    return content[:200] + '...'
def get_all_tags():
    with _get_db() as db:
        rows = db.execute('SELECT DISTINCT tags FROM documents WHERE tags != ""').fetchall()
        all_tags = set()
        for r in rows:
            for t in r['tags'].split(','):
                t = t.strip()
                if t:
                    all_tags.add(t)
        return sorted(all_tags)


def update_document_tags(doc_id, tags):
    """Update tags for a document and refresh FTS index"""
    with _get_db() as db:
        doc = db.execute('SELECT * FROM documents WHERE id = ?', (doc_id,)).fetchone()
        if doc is None:
            return False
        now = datetime.now().isoformat()
        db.execute('UPDATE documents SET tags = ?, updated_at = ? WHERE id = ?', (tags, now, doc_id))
        # Update FTS index
        full_text = f"{doc['title']} {doc['markdown_content'] or ''} {tags}"
        db.execute('DELETE FROM documents_fts WHERE id = ?', (doc_id,))
        db.execute('INSERT INTO documents_fts (id, title, content, tags) VALUES (?, ?, ?, ?)',
                   (doc_id, doc['title'], full_text, tags))
        return True


def update_document_content(doc_id, markdown_content):
    """Update markdown content for a document and refresh FTS index"""
    with _get_db() as db:
        doc = db.execute('SELECT * FROM documents WHERE id = ?', (doc_id,)).fetchone()
        if doc is None:
            return False
        now = datetime.now().isoformat()
        db.execute('UPDATE documents SET markdown_content = ?, updated_at = ? WHERE id = ?',
                   (markdown_content, now, doc_id))
        # Update FTS index
        tags = doc['tags'] or ''
        full_text = f"{doc['title']} {markdown_content or ''} {tags}"
        db.execute('DELETE FROM documents_fts WHERE id = ?', (doc_id,))
        db.execute('INSERT INTO documents_fts (id, title, content, tags) VALUES (?, ?, ?, ?)',
                   (doc_id, doc['title'], full_text, tags))
        return True
