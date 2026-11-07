"""Derived SQLite index over the transformation memory catalog.

``memory.json`` and the content-addressed ``evidence/*.json`` files remain the
published, authoritative format. This index is a disposable cache built from
them: it lets search, hints and "already optimized function" lookups run as
SQL queries instead of re-reading and re-hashing every evidence file on each
``prepare``. It is rebuilt incrementally whenever ``memory.json`` changes and
can be deleted at any time.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .project import digest

SCHEMA = 1
NAME = 'memory.index.sqlite3'

DDL = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS patterns(key TEXT PRIMARY KEY, strategy TEXT NOT NULL, definition TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS configurations(pattern_key TEXT NOT NULL, configuration_id TEXT NOT NULL, context TEXT NOT NULL,
    mode TEXT, backend TEXT, stage TEXT, family TEXT, engine_version TEXT, gpu_name TEXT, target_id TEXT,
    PRIMARY KEY(pattern_key, configuration_id));
CREATE TABLE IF NOT EXISTS evidence(id TEXT NOT NULL, pattern_key TEXT NOT NULL, file TEXT NOT NULL, sha256 TEXT NOT NULL,
    observation_id TEXT NOT NULL, outcome TEXT NOT NULL, configuration_id TEXT NOT NULL, target_id TEXT NOT NULL,
    PRIMARY KEY(pattern_key, id));
CREATE TABLE IF NOT EXISTS changed(evidence_id TEXT NOT NULL, pattern_key TEXT NOT NULL, name TEXT NOT NULL,
    exact_id TEXT NOT NULL, renamed_id TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS changed_exact ON changed(exact_id);
CREATE INDEX IF NOT EXISTS changed_renamed ON changed(renamed_id);
CREATE INDEX IF NOT EXISTS evidence_configuration ON evidence(pattern_key, configuration_id);
"""

CONTEXT_COLUMNS = ('mode', 'backend', 'stage', 'family', 'engine_version', 'configuration_id', 'gpu_name', 'target_id')


def _connect(root: Path) -> sqlite3.Connection:
    """Open the on-disk index, or an in-memory one for read-only memory folders."""
    try:
        db = sqlite3.connect(root / NAME, timeout=30)
        db.execute('PRAGMA journal_mode=WAL')
        db.executescript(DDL)
    except sqlite3.OperationalError:
        db = sqlite3.connect(':memory:')
        db.executescript(DDL)
    db.row_factory = sqlite3.Row
    return db


def _configuration_columns(context: dict) -> dict:
    from .targets import describe

    return {
        'mode': context.get('mode'),
        'backend': context.get('backend'),
        'stage': context.get('stage'),
        'family': context.get('family'),
        'engine_version': context.get('engine_version'),
        'gpu_name': (context.get('environment') or {}).get('hardware', {}).get('name'),
        'target_id': describe(context)['id'],
    }


def open_index(memory) -> sqlite3.Connection | None:
    """Return an index synchronized with memory.json, or None when no memory exists."""
    catalog_path = memory.root / 'memory.json'
    if not catalog_path.is_file():
        return None
    db = _connect(memory.root)
    version = digest(catalog_path)
    row = db.execute("SELECT value FROM meta WHERE key='catalog'").fetchone()
    if row and row[0] == f'{SCHEMA}:{version}':
        return db
    catalog = memory._load()
    with db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('DELETE FROM patterns')
        db.execute('DELETE FROM configurations')
        known = {
            (r['pattern_key'], r['id']): r['sha256'] for r in db.execute('SELECT pattern_key,id,sha256 FROM evidence')
        }
        wanted = set()
        for key, entry in catalog['patterns'].items():
            definition = entry['definition']
            db.execute(
                'INSERT INTO patterns VALUES(?,?,?)',
                (key, definition['strategy'], json.dumps(definition, ensure_ascii=False)),
            )
            for configuration_id, item in entry.get('configurations', {}).items():
                columns = _configuration_columns(item['context'])
                db.execute(
                    'INSERT INTO configurations VALUES(?,?,?,?,?,?,?,?,?,?)',
                    (
                        key,
                        configuration_id,
                        json.dumps(item['context'], ensure_ascii=False),
                        *[
                            columns[c]
                            for c in ('mode', 'backend', 'stage', 'family', 'engine_version', 'gpu_name', 'target_id')
                        ],
                    ),
                )
            for evidence_id, ref in entry['evidence'].items():
                wanted.add((key, evidence_id))
                if known.get((key, evidence_id)) == ref['sha256']:
                    continue
                value = memory._read(ref)  # verifies the content checksum
                from .memory import evidence_target

                db.execute('DELETE FROM evidence WHERE pattern_key=? AND id=?', (key, evidence_id))
                db.execute('DELETE FROM changed WHERE pattern_key=? AND evidence_id=?', (key, evidence_id))
                db.execute(
                    'INSERT INTO evidence VALUES(?,?,?,?,?,?,?,?)',
                    (
                        evidence_id,
                        key,
                        ref['file'],
                        ref['sha256'],
                        value['observation_id'],
                        value['outcome'],
                        value['context']['configuration_id'],
                        evidence_target(value)['id'],
                    ),
                )
                for f in memory._changed(value):
                    db.execute(
                        'INSERT INTO changed VALUES(?,?,?,?,?)',
                        (evidence_id, key, f['name'], f['exact_id'], f['renamed_id']),
                    )
        for key, evidence_id in set(known) - wanted:
            db.execute('DELETE FROM evidence WHERE pattern_key=? AND id=?', (key, evidence_id))
            db.execute('DELETE FROM changed WHERE pattern_key=? AND evidence_id=?', (key, evidence_id))
        db.execute("INSERT OR REPLACE INTO meta VALUES('catalog',?)", (f'{SCHEMA}:{version}',))
    return db


def matching_configurations(db, key: str, context: dict) -> list[sqlite3.Row]:
    clauses, values = ['pattern_key=?'], [key]
    for column in CONTEXT_COLUMNS:
        if column in context:
            clauses.append(f'{column} IS ?')
            values.append(context[column])
    return db.execute('SELECT * FROM configurations WHERE ' + ' AND '.join(clauses), values).fetchall()


def evidence_rows(db, key: str, configuration_ids=None) -> list[sqlite3.Row]:
    rows = db.execute('SELECT * FROM evidence WHERE pattern_key=? ORDER BY id', (key,)).fetchall()
    if configuration_ids is None:
        return rows
    return [r for r in rows if r['configuration_id'] in configuration_ids]


def changed_matches(db, exact_ids, renamed_ids) -> list[sqlite3.Row]:
    exact_ids, renamed_ids = list(exact_ids), list(renamed_ids)
    found = []
    # Stay well below SQLite's bound-parameter limit on very large shaders.
    for column, ids in (('exact_id', exact_ids), ('renamed_id', renamed_ids)):
        for start in range(0, len(ids), 500):
            chunk = ids[start : start + 500]
            found += db.execute(
                f'''SELECT c.*, e.outcome, e.target_id, e.file, e.sha256 FROM changed c
                JOIN evidence e ON e.id=c.evidence_id AND e.pattern_key=c.pattern_key
                WHERE c.{column} IN ({','.join('?' * len(chunk))})''',
                chunk,
            ).fetchall()
    return found
