"""Append-only variant graph in SQLite, with immutable source snapshots."""

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import json
import sqlite3
import uuid
from cytools_core.storage import RuntimeLock
from .project import write_json


def utc():
    return datetime.now(timezone.utc).isoformat()


class History:
    def __init__(self, root: Path, *, writable=True):
        self.root = root.resolve()
        if writable:
            self.root.mkdir(parents=True, exist_ok=True)
            self.lock = RuntimeLock(self.root / "experiment.lock.sqlite3")
            self.db = sqlite3.connect(self.root / "history.sqlite3")
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS variants(id TEXT PRIMARY KEY,parent TEXT,created TEXT NOT NULL,
                    status TEXT NOT NULL,reason TEXT NOT NULL,source_sha256 TEXT NOT NULL,metadata TEXT NOT NULL,result TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
            """)
            self.db.execute(
                "UPDATE variants SET status='interrupted',reason='Previous process stopped before completion' WHERE status='evaluating'"
            )
            self.db.commit()
        else:
            self.lock = None
            self.db = sqlite3.connect((self.root / "history.sqlite3").as_uri() + "?mode=ro", uri=True)
        self.db.row_factory = sqlite3.Row

    def close(self):
        self.db.close()
        if self.lock:
            self.lock.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def setting(self, key, default=None):
        row = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, json.dumps(value, allow_nan=False)))
        self.db.commit()

    def add(self, parent, sha, metadata):
        vid = uuid.uuid4().hex[:16]
        self.db.execute(
            "INSERT INTO variants VALUES(?,?,?,?,?,?,?,?)",
            (vid, parent, utc(), "evaluating", "", sha, json.dumps(metadata), "{}"),
        )
        self.db.commit()
        return vid

    def finish(self, vid, status, reason, result):
        # get() rebases file references to this checkout. A later update must save
        # that coordinate system too, including newly appended host validations.
        if 'artifact_root' in result:
            result = {**result, 'artifact_root': str(self.root)}
        self.db.execute(
            "UPDATE variants SET status=?,reason=?,result=? WHERE id=?",
            (status, reason, json.dumps(result, allow_nan=False), vid),
        )
        self.db.commit()
        write_json(self.root / "variants" / vid / "result.json", self.get(vid))

    def get(self, vid):
        row = self.db.execute("SELECT * FROM variants WHERE id=?", (vid,)).fetchone()
        if not row:
            raise ValueError(f"Unknown variant: {vid}")
        v = dict(row)
        v["metadata"] = json.loads(v["metadata"])
        v["result"] = json.loads(v["result"])
        # Saved bundles can be moved. Original commands remain audit data; file references
        # into this experiment are rebound to its current root when read.
        origin = v["result"].get("artifact_root", self.setting("origin_root"))
        if origin and origin != str(self.root):

            def rebase(value):
                if isinstance(value, dict):
                    return {k: rebase(v) for k, v in value.items()}
                if isinstance(value, list):
                    return [rebase(v) for v in value]
                if isinstance(value, str) and (value.startswith(origin + "\\") or value.startswith(origin + "/")):
                    return str(self.root) + value[len(origin) :]
                return value

            v["result"] = rebase(v["result"])
        return v

    def variants(self):
        return [self.get(r[0]) for r in self.db.execute("SELECT id FROM variants ORDER BY created,id")]

    def source_dir(self, vid):
        return self.root / "variants" / vid / "source"


VALID = {"baseline", "valid_intermediate", "valid_improved", "valid_unstable"}
