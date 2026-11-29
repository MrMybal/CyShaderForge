"""Persistent, source-aware HLSL duplicate and similarity index. No GPU required."""

from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3

from .hlsl_functions import VERSION, analyze, fingerprint, shingles, similarity
from .app_paths import DATA_DIR
from .project import confined, digest, write_json

SUFFIXES = {'.hlsl', '.hlsli', '.ush', '.usf'}
MAX_FILES = 512
MAX_SCAN_BYTES = 32 * 1024**2
MAX_INDEX_BYTES = 32 * 1024**2
MAX_NEIGHBORS = 64
SCOPE = 'Static lexical/structural discovery. Matches are not output equivalence, measured gains or permission to replace source.'


class FunctionIndex:
    def __init__(self, directory=None, *, maximum_bytes=None):
        self.directory = Path(directory or os.getenv('CYSF_FUNCTION_INDEX_DIR', DATA_DIR / 'function-index')).resolve()
        self.path = self.directory / 'functions.sqlite3'
        self.maximum_bytes = (
            maximum_bytes
            if maximum_bytes is not None
            else int(os.getenv('CYSF_FUNCTION_INDEX_MAX_MIB', str(MAX_INDEX_BYTES // 1024**2))) * 1024**2
        )
        if type(self.maximum_bytes) is not int or not 1024**2 <= self.maximum_bytes <= 1024**3:
            raise ValueError('Function index capacity must be 1 MiB..1 GiB; default 32 MiB')

    @contextmanager
    def _db(self, write=False):
        if write:
            self.directory.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path if write else self.path.as_uri() + '?mode=ro', uri=not write, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            if write:
                db.execute('PRAGMA foreign_keys=ON')
                db.execute(
                    'PRAGMA max_page_count=' + str(self.maximum_bytes // db.execute('PRAGMA page_size').fetchone()[0])
                )
                version = db.execute('PRAGMA user_version').fetchone()[0]
                if version not in (0, 2):
                    raise ValueError('Unsupported function index schema; choose a new index directory')
                db.executescript('''
                CREATE TABLE IF NOT EXISTS sources(id INTEGER PRIMARY KEY,key TEXT NOT NULL UNIQUE,path TEXT NOT NULL,sha TEXT NOT NULL,context TEXT NOT NULL,warnings TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS definitions(id TEXT PRIMARY KEY,name TEXT NOT NULL,signature TEXT NOT NULL,renamed_id TEXT NOT NULL,tokens TEXT NOT NULL,token_count INTEGER NOT NULL,calls TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS def_name ON definitions(name);
                CREATE INDEX IF NOT EXISTS def_renamed ON definitions(renamed_id);
                CREATE TABLE IF NOT EXISTS occurrences(id INTEGER PRIMARY KEY,source_id INTEGER NOT NULL REFERENCES sources(id),definition_id TEXT NOT NULL REFERENCES definitions(id),line INTEGER NOT NULL,end_line INTEGER NOT NULL,start INTEGER NOT NULL,end INTEGER NOT NULL,dependency_id TEXT NOT NULL,dependency_complete INTEGER NOT NULL);
                CREATE INDEX IF NOT EXISTS occ_definition ON occurrences(definition_id);
                CREATE INDEX IF NOT EXISTS occ_source ON occurrences(source_id);
                CREATE TABLE IF NOT EXISTS grams(gram TEXT NOT NULL,definition_id TEXT NOT NULL REFERENCES definitions(id),PRIMARY KEY(gram,definition_id));
                CREATE TABLE IF NOT EXISTS neighbors(a TEXT NOT NULL,b TEXT NOT NULL,score REAL NOT NULL,PRIMARY KEY(a,b));
                CREATE INDEX IF NOT EXISTS neighbors_b ON neighbors(b);
                CREATE TABLE IF NOT EXISTS calls(definition_id TEXT NOT NULL REFERENCES definitions(id) ON DELETE CASCADE,callee TEXT NOT NULL,count INTEGER NOT NULL,PRIMARY KEY(definition_id,callee));
                CREATE INDEX IF NOT EXISTS calls_callee ON calls(callee);
                PRAGMA user_version=2;
                ''')
                db.execute('BEGIN IMMEDIATE')
            yield db
            if write:
                db.commit()
        except sqlite3.DatabaseError as exc:
            db.rollback()
            raise ValueError('Function index database error or configured capacity reached: ' + str(exc)) from exc
        finally:
            db.close()

    def _definition(self, db, function):
        key = function['exact_id']
        if db.execute('SELECT 1 FROM definitions WHERE id=?', (key,)).fetchone():
            return False
        values = function['renamed_tokens']
        literal = function['tokens']
        features = sorted(set(sorted(shingles(values))[:32]) | set(sorted(shingles(literal))[:32]))
        candidates = []
        if features and len(values) >= 10:
            sql = (
                'SELECT d.id,d.tokens FROM definitions d JOIN grams g ON g.definition_id=d.id WHERE g.gram IN ('
                + ','.join('?' for _ in features)
                + ') AND d.token_count BETWEEN ? AND ? AND d.renamed_id<>? GROUP BY d.id HAVING COUNT(*)>=2 ORDER BY COUNT(*) DESC,d.id LIMIT ?'
            )
            candidates = db.execute(
                sql, [*features, int(len(values) * 0.7), int(len(values) / 0.7), function['renamed_id'], MAX_NEIGHBORS]
            ).fetchall()
        db.execute(
            'INSERT INTO definitions VALUES(?,?,?,?,?,?,?)',
            (
                key,
                function['name'],
                function['signature'],
                function['renamed_id'],
                json.dumps({'renamed': values, 'lexical': literal}, separators=(',', ':')),
                len(values),
                json.dumps(function['calls']),
            ),
        )
        db.executemany('INSERT INTO grams VALUES(?,?)', [(feature, key) for feature in features])
        db.executemany(
            'INSERT INTO calls VALUES(?,?,?)', [(key, name, count) for name, count in function['calls'].items()]
        )
        for row in candidates:
            stored = json.loads(row['tokens'])
            # Read early development rows too; fresh scans retain both views.
            if isinstance(stored, list):
                stored = {'renamed': stored, 'lexical': stored}
            score = max(similarity(values, stored['renamed']), similarity(literal, stored['lexical']))
            if score >= 0.8:
                a, b = sorted([key, row['id']])
                db.execute('INSERT OR IGNORE INTO neighbors VALUES(?,?,?)', (a, b, score))
        return True

    def observe_files(self, files, *, context=None, file_contexts=None, cancellation=None):
        files = list(dict.fromkeys(Path(f).resolve() for f in files))
        work = []
        seen = set()
        for file in files:
            contexts = (file_contexts or {}).get(str(file), [context or {}])
            if isinstance(contexts, dict):
                contexts = [contexts]
            for current in contexts:
                encoded = json.dumps(current, sort_keys=True, ensure_ascii=False, allow_nan=False)
                if len(encoded.encode()) > 65536:
                    raise ValueError('Function compiler context exceeds 64 KiB')
                key = fingerprint([VERSION, str(file), encoded])
                if key not in seen:
                    work.append((file, current, encoded, key))
                    seen.add(key)
        if not work or len(work) > MAX_FILES:
            raise ValueError('Scan requires 1..512 explicit HLSL file contexts')
        total = sum(p.stat().st_size for p, _, _, _ in work)
        if total > MAX_SCAN_BYTES:
            raise ValueError('HLSL scan exceeds 32 MiB; select a smaller explicit batch')
        source_ids = []
        changed = 0
        new_definitions = 0
        warnings = []
        with self._db(write=True) as db:
            for file, current, encoded, key in work:
                if cancellation:
                    cancellation.check()
                sha = digest(file)
                old = db.execute('SELECT id,sha,warnings FROM sources WHERE key=?', (key,)).fetchone()
                if old and old['sha'] == sha:
                    source_ids.append(old['id'])
                    warnings.extend({'file': str(file), 'message': w} for w in json.loads(old['warnings']))
                    continue
                analysis = analyze(file.read_text(encoding='utf-8-sig'), current)
                if digest(file) != sha:
                    raise ValueError('HLSL source changed during indexing: ' + str(file))
                if old:
                    db.execute('DELETE FROM occurrences WHERE source_id=?', (old['id'],))
                db.execute(
                    'INSERT INTO sources(key,path,sha,context,warnings) VALUES(?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET sha=excluded.sha,warnings=excluded.warnings',
                    (key, str(file), sha, encoded, json.dumps(analysis['warnings'])),
                )
                sid = db.execute('SELECT id FROM sources WHERE key=?', (key,)).fetchone()[0]
                source_ids.append(sid)
                for number, f in enumerate(analysis['functions']):
                    if cancellation and number % 32 == 0:
                        cancellation.check()
                    new_definitions += self._definition(db, f)
                    db.execute(
                        'INSERT INTO occurrences(source_id,definition_id,line,end_line,start,end,dependency_id,dependency_complete) VALUES(?,?,?,?,?,?,?,?)',
                        (
                            sid,
                            f['exact_id'],
                            f['line'],
                            f['end_line'],
                            f['start'],
                            f['end'],
                            f['dependency_context_id'],
                            int(f['dependency_complete']),
                        ),
                    )
                changed += 1
                warnings.extend({'file': str(file), 'message': w} for w in analysis['warnings'])
            unused = (
                'SELECT id FROM definitions d WHERE NOT EXISTS(SELECT 1 FROM occurrences o WHERE o.definition_id=d.id)'
            )
            db.execute('DELETE FROM grams WHERE definition_id IN (' + unused + ')')
            db.execute('DELETE FROM neighbors WHERE a IN (' + unused + ') OR b IN (' + unused + ')')
            db.execute('DELETE FROM definitions WHERE id IN (' + unused + ')')
            report = self._summary(db, source_ids)
        report.update(
            index=str(self.path),
            schemaVersion=1,
            analysis_version=VERSION,
            files_scanned=len(work),
            changed_files=changed,
            cached_files=len(work) - changed,
            new_definitions=new_definitions,
            input_bytes=total,
            index_bytes=self.path.stat().st_size,
            index_capacity_bytes=self.maximum_bytes,
            warnings=warnings[:100],
            scope=SCOPE,
            validated=False,
            benchmarked=False,
        )
        return report

    def observe_project(self, project, source_root, *, cancellation=None):
        from .pipeline import source_files, sources

        root = Path(source_root)
        context = {
            'kind': 'project',
            'backend': project['backend'],
            'compilation': [
                {k: v for k, v in source.items() if k not in ('file', 'dependencies')} for source in sources(project)
            ],
            'includes': {
                name: digest(confined(root, name))
                for source in sources(project)
                for name in source.get('dependencies', [])
            },
        }
        return self.observe_files(
            [confined(root, f) for f in source_files(project)], context=context, cancellation=cancellation
        )

    def observe_unreal(self, root, parent=None, *, cancellation=None):
        from .history import History

        with History(Path(root), writable=False) as h:
            capture = h.setting('capture')
            vid = parent or h.setting('selected')
            file = h.source_dir(vid) / 'source.hlsl'
        return self.observe_files(
            [file],
            context={
                'kind': 'unreal',
                'engine_version': capture['engine_version'],
                'capture_context_id': capture['context_id'],
                'selection': capture['selection'],
            },
            cancellation=cancellation,
        )

    def _locations(self, db, key, limit=5, availability=None):
        rows = [
            dict(row)
            for row in db.execute(
                '''SELECT s.path AS file,s.sha AS source_sha256,o.line,o.end_line,o.start,o.end,
            o.dependency_id AS dependency_context_id,o.dependency_complete FROM occurrences o JOIN sources s ON s.id=o.source_id
            WHERE o.definition_id=? ORDER BY s.path,o.line LIMIT ?''',
                (key, limit),
            )
        ]
        if availability is not None:
            for row in rows:
                if row['file'] not in availability:
                    availability[row['file']] = Path(row['file']).is_file()
                row['source_available'] = availability[row['file']]
        return rows

    def _group(self, db, key, availability=None):
        row = db.execute(
            '''SELECT d.id AS function_id,d.name,d.signature,d.renamed_id,d.token_count,d.calls,COUNT(o.id) AS occurrences,
            COUNT(DISTINCT o.source_id) AS sources,COUNT(DISTINCT o.dependency_id) AS dependency_contexts
            FROM definitions d JOIN occurrences o ON o.definition_id=d.id WHERE d.id=? GROUP BY d.id''',
            (key,),
        ).fetchone()
        if row is None:
            return None
        result = {**dict(row), 'locations': self._locations(db, key, availability=availability), 'validated': False}
        result['calls'] = json.loads(row['calls'])
        return result

    def _summary(self, db, source_ids):
        marks = ','.join('?' for _ in source_ids)
        count = db.execute(
            'SELECT COUNT(*),COUNT(DISTINCT definition_id) FROM occurrences WHERE source_id IN (' + marks + ')',
            source_ids,
        ).fetchone()
        exact = db.execute(
            '''SELECT d.id,COUNT(all_o.id) AS n FROM definitions d JOIN occurrences all_o ON all_o.definition_id=d.id
            WHERE d.id IN (SELECT definition_id FROM occurrences WHERE source_id IN ('''
            + marks
            + '''))
            GROUP BY d.id HAVING COUNT(all_o.id)>1 ORDER BY n DESC,d.token_count DESC,d.id LIMIT 20''',
            source_ids,
        ).fetchall()
        renamed = db.execute(
            '''SELECT d.renamed_id,COUNT(DISTINCT d.id) AS variants,COUNT(o.id) AS occurrences
            FROM definitions d JOIN occurrences o ON o.definition_id=d.id
            WHERE d.renamed_id IN (SELECT dd.renamed_id FROM definitions dd JOIN occurrences oo ON oo.definition_id=dd.id WHERE oo.source_id IN ('''
            + marks
            + '''))
            GROUP BY d.renamed_id HAVING COUNT(DISTINCT d.id)>1 ORDER BY occurrences DESC,d.renamed_id LIMIT 20''',
            source_ids,
        ).fetchall()
        near = db.execute(
            '''SELECT n.a,n.b,n.score FROM neighbors n WHERE (n.a IN (SELECT definition_id FROM occurrences WHERE source_id IN ('''
            + marks
            + '''))
            OR n.b IN (SELECT definition_id FROM occurrences WHERE source_id IN ('''
            + marks
            + ''')))
            AND EXISTS(SELECT 1 FROM occurrences WHERE definition_id=n.a) AND EXISTS(SELECT 1 FROM occurrences WHERE definition_id=n.b)
            ORDER BY n.score DESC,n.a,n.b LIMIT 20''',
            [*source_ids, *source_ids],
        ).fetchall()
        repeated = db.execute(
            '''SELECT c.callee,SUM(c.count) AS static_call_sites FROM calls c JOIN occurrences o ON o.definition_id=c.definition_id
            WHERE o.source_id IN ('''
            + marks
            + ''') GROUP BY c.callee HAVING SUM(c.count)>1 ORDER BY static_call_sites DESC,c.callee LIMIT 20''',
            source_ids,
        ).fetchall()
        return {
            'function_definitions': count[0],
            'unique_exact_functions': count[1],
            'exact_groups': [self._group(db, row['id']) for row in exact],
            'renamed_groups': [
                {
                    **dict(row),
                    'examples': [
                        dict(f)
                        for f in db.execute(
                            'SELECT DISTINCT d.id AS function_id,d.name FROM definitions d JOIN occurrences o ON o.definition_id=d.id WHERE d.renamed_id=? ORDER BY d.name,d.id LIMIT 5',
                            (row['renamed_id'],),
                        )
                    ],
                }
                for row in renamed
            ],
            'similar_pairs': [
                {
                    **dict(row),
                    'a_name': db.execute('SELECT name FROM definitions WHERE id=?', (row['a'],)).fetchone()[0],
                    'b_name': db.execute('SELECT name FROM definitions WHERE id=?', (row['b'],)).fetchone()[0],
                }
                for row in near
            ],
            'repeated_calls': [dict(row) for row in repeated],
            'matching_policy': {
                'exact': 'Same lexical signature/body, ignoring whitespace and comments.',
                'renamed': 'Parameter/local/self names normalized; review binding and scope before use.',
                'similar': 'Candidate shingle/token similarity, not semantic identity; maximum 64 neighbors evaluated per new definition.',
                'dependency_context': 'Includes globals, preprocessor directives, compiler metadata and transitive in-file callees. Overloads conservatively include every matching definition.',
                'group_limit': 20,
                'occurrence_samples_per_group': 5,
            },
        }

    def query(self, query='', *, limit=20, minimum_similarity=0.85):
        if not isinstance(query, str) or len(query) > 256:
            raise ValueError('Function query exceeds 256 characters')
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError('Function result limit must be 1..100')
        if not 0.8 <= minimum_similarity <= 1:
            raise ValueError('Similarity threshold must be .8..1')
        result = {
            'index': str(self.path),
            'query': query,
            'groups': [],
            'scope': SCOPE,
            'validated': False,
            'benchmarked': False,
        }
        if not self.path.exists():
            return result
        availability = {}
        with self._db() as db:
            escaped = query.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
            rows = db.execute(
                '''SELECT d.id,COUNT(o.id) AS n FROM definitions d JOIN occurrences o ON o.definition_id=d.id
                WHERE d.id=? OR d.renamed_id=? OR d.name LIKE ? ESCAPE '\\'
                GROUP BY d.id ORDER BY n DESC,d.name,d.id LIMIT ?''',
                (query, query, '%' + escaped + '%', limit),
            ).fetchall()
            for row in rows:
                group = self._group(db, row['id'], availability)
                alternatives = db.execute(
                    '''SELECT d.id FROM definitions d WHERE d.renamed_id=? AND d.id<>?
                    AND EXISTS(SELECT 1 FROM occurrences o WHERE o.definition_id=d.id) ORDER BY d.id LIMIT ?''',
                    (group['renamed_id'], row['id'], limit),
                ).fetchall()
                group['renamed_matches'] = [self._group(db, other['id'], availability) for other in alternatives]
                near = db.execute(
                    '''SELECT CASE WHEN a=? THEN b ELSE a END AS other,score FROM neighbors
                    WHERE (a=? OR b=?) AND score>=? ORDER BY score DESC,other LIMIT ?''',
                    (row['id'], row['id'], row['id'], minimum_similarity, limit),
                ).fetchall()
                group['similar_matches'] = [
                    {'score': other['score'], 'group': g}
                    for other in near
                    if (g := self._group(db, other['other'], availability))
                ]
                name = group['name'].rsplit('::', 1)[-1]
                group['callers'] = [
                    dict(c)
                    for c in db.execute(
                        '''SELECT d.name,s.path AS file,o.line,c.count AS static_call_sites
                    FROM calls c JOIN occurrences o ON o.definition_id=c.definition_id JOIN sources s ON s.id=o.source_id
                    JOIN definitions d ON d.id=o.definition_id WHERE c.callee IN (?,?) ORDER BY c.count DESC,s.path,o.line LIMIT ?''',
                        (group['name'], name, limit),
                    )
                ]
                result['groups'].append(group)
        return result


def scan(index, sources, *, context=None, cancellation=None):
    """Resolve explicit files/directories/projects/captures without copying them."""
    files = []
    contexts = {}
    for value in sources:
        path = Path(value).resolve()
        if path.is_dir():
            for file in path.rglob('*'):
                if file.is_file() and file.suffix.lower() in SUFFIXES:
                    if not file.resolve().is_relative_to(path):
                        raise ValueError('HLSL directory scan escaped through a link')
                    files.append(file)
                    if len(files) > MAX_FILES:
                        raise ValueError('HLSL directory scan exceeds 512 files; select explicit batches')
        elif path.suffix.lower() == '.json':
            if path.stat().st_size > 2 * 1024**2:
                raise ValueError('HLSL scan manifest exceeds 2 MiB')
            manifest = json.loads(path.read_text(encoding='utf-8-sig'))
            if manifest.get('producer') == 'CyShaderForge.Unreal':
                from .unreal import load_capture

                capture = load_capture(path.parent)
                file = confined(path.parent, capture['source'])
                files.append(file)
                contexts.setdefault(str(file), []).append(
                    {
                        'caller': context or {},
                        'capture_context_id': capture['context_id'],
                        'engine_version': capture['engine_version'],
                        'selection': capture['selection'],
                    }
                )
            elif manifest.get('schemaVersion') in (1, 2) and 'source' in manifest:
                from .project import load_project
                from .pipeline import source_files, sources as compilation_sources

                project = load_project(path)
                selected = [confined(path.parent, name) for name in source_files(project)]
                files.extend(selected)
                metadata = {
                    'caller': context or {},
                    'backend': project['backend'],
                    'compilation': compilation_sources(project),
                    'includes': {
                        name: digest(confined(path.parent, name))
                        for src in compilation_sources(project)
                        for name in src.get('dependencies', [])
                    },
                }
                for f in selected:
                    contexts.setdefault(str(f), []).append(metadata)
            else:
                raise ValueError('Select HLSL, a project manifest or a verified Unreal capture manifest')
        elif path.is_file():
            files.append(path)
        else:
            raise ValueError('Missing HLSL source: ' + str(path))
    # Different source contexts are never pooled as if they shared compiler flags.
    # Explicit capture manifests are scanned independently; the report still sees
    # all previously indexed lexical matches across those contexts.
    return index.observe_files(files, context=context, file_contexts=contexts, cancellation=cancellation)


def prompt_summary(report):
    """Bound prompt size; full groups/occurrences remain queryable through SDK/MCP."""
    return {
        k: report[k]
        for k in (
            'index',
            'function_definitions',
            'unique_exact_functions',
            'renamed_groups',
            'similar_pairs',
            'repeated_calls',
            'scope',
        )
    } | {
        'exact_groups': [
            {k: g[k] for k in ('function_id', 'name', 'occurrences', 'sources', 'dependency_contexts')}
            for g in report['exact_groups']
        ],
        'usage': 'Review one representative per exact/renamed group first. functions_query retrieves source locations, callers and neighbors. Reuse discovery and hypotheses; compile and validate each applicable context. Never inherit equivalence or performance from a similarity score.',
        'validated': False,
    }


def automatic(
    index,
    context,
    report_file,
    *,
    project=None,
    source_root=None,
    unreal_root=None,
    parent=None,
    files=None,
    compiler_context=None,
):
    """Discovery does not replace compilation or reject a shader it cannot parse."""
    try:
        if unreal_root:
            report = index.observe_unreal(unreal_root, parent, cancellation=context.cancellation)
        elif project is not None:
            report = index.observe_project(project, source_root, cancellation=context.cancellation)
        else:
            report = index.observe_files(files, context=compiler_context, cancellation=context.cancellation)
        write_json(Path(report_file), report)
        context.log(
            'HLSL functions: '
            + str(report['function_definitions'])
            + ' definitions, '
            + str(len(report['exact_groups']))
            + ' repeated exact groups, '
            + str(len(report['renamed_groups']))
            + ' renamed groups'
        )
        return {'available': True, 'report': str(report_file), **prompt_summary(report)}
    except (ValueError, OSError) as exc:
        report = {'available': False, 'error': str(exc), 'scope': SCOPE, 'validated': False}
        write_json(Path(report_file), report)
        context.log('HLSL function discovery incomplete: ' + str(exc))
        return report
