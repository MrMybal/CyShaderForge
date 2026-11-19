"""Stage and export job files with explicit ownership and bounded copying."""

import hashlib
import json
import os
import shutil
import time
from pathlib import Path
from urllib.parse import unquote
from uuid import uuid4

import psutil

from .jobs import TERMINAL, CyToolError, Principal, map_strings


def clean_session(runtime, session, jobs):
    for job in jobs:
        for recorded in job.get('artifactProcesses', []):
            try:
                process = psutil.Process(recorded['pid'])
                if process.create_time() == recorded['created'] and process.is_running():
                    return
            except psutil.NoSuchProcess:
                pass
            except psutil.AccessDenied:
                return
    if session.get('inputDirectory'):
        staged = input_directory(runtime, session)
        if staged.exists():
            shutil.rmtree(staged)
    if session.get('temporary'):
        for job in jobs:
            if job.get('artifactsDeleted'):
                continue
            root = runtime.workspace(job)
            if root.exists():
                shutil.rmtree(root)
            job.update(artifactsDeleted=True, outputs=None, parameters={})
            runtime.save_job(job)
    session.update(closed=True, cleanupPending=False, cleanedAt=time.time())
    session.pop('cleanupError', None)


def input_directory(runtime, session):
    namespace = hashlib.sha256(str(runtime.root).encode()).hexdigest()[:24]
    base = Path(session.get('inputBase', runtime.input_root / '.cysf-tasks' / namespace))
    staged = Path(session.get('inputDirectory', base / session['sessionId']))
    if (
        staged != base / session['sessionId']
        or staged.resolve() != staged
        or not staged.is_relative_to(runtime.input_root)
    ):
        raise CyToolError('AccessDenied', 'Input staging directory was redirected')
    return staged


def import_file(runtime, principal, session_id, source, companions=()):
    source = Path(source).expanduser()
    if not source.is_absolute():
        raise CyToolError('InvalidInput', 'Provide an absolute local source path')
    source = source.resolve()
    if not source.is_file():
        raise CyToolError('MissingInput', 'Source file unavailable')
    with runtime.condition:
        session = runtime.session(principal, session_id)
        runtime.check_path(principal, source)
        staged = input_directory(runtime, session)
        session.update(inputDirectory=str(staged), inputBase=str(staged.parent))
        runtime.renew(session)
        bundle = staged / uuid4().hex
        files = []
        remaining = runtime.input_max_bytes
        names = dict.fromkeys((source.name, *mesh_companions(source), *companions))
        if len(names) > 1000:
            raise CyToolError('InputTooLarge', 'Too many input companions')
        try:
            for name in names:
                relative = Path(name)
                origin = (source.parent / relative).resolve()
                if relative.is_absolute() or '..' in relative.parts or not origin.is_relative_to(source.parent):
                    raise CyToolError('AccessDenied', 'Input companion outside the source directory')
                runtime.check_path(principal, origin)
                if not origin.is_file():
                    raise CyToolError('MissingInput', 'Missing input companion: ' + name)
                destination = bundle / relative
                item = copy_input(origin, destination, remaining)
                remaining -= item['sizeBytes']
                files.append(item)
        except BaseException:
            if bundle.exists():
                shutil.rmtree(bundle)
            raise
        path = bundle / source.name
        return dict(
            sessionId=session_id,
            path=str(path),
            relativePath=str(path.relative_to(runtime.input_root)),
            files=files,
            temporary=True,
        )


def copy_input(source, destination, limit):
    destination.parent.mkdir(parents=True, exist_ok=True)
    checksum = hashlib.sha256()
    size = 0
    with source.open('rb') as reader, destination.open('xb') as writer:
        before = os.fstat(reader.fileno())
        for chunk in iter(lambda: reader.read(1024 * 1024), b''):
            size += len(chunk)
            if size > limit:
                raise CyToolError('InputTooLarge', 'Input bundle exceeds the configured size')
            checksum.update(chunk)
            writer.write(chunk)
        after = os.fstat(reader.fileno())
        if size != before.st_size or before.st_mtime_ns != after.st_mtime_ns:
            raise CyToolError('InputChanged', 'Input changed during import')
    return dict(path=str(destination), sha256=checksum.hexdigest(), sizeBytes=size)


def prepare_inputs(runtime, job, args):
    for field in runtime.input_fields.get(job['operationId'], ()):
        if not args.get(field):
            continue
        source = Path(args[field]).expanduser()
        if not source.is_absolute():
            source = (runtime.input_root / source).resolve()
            if not source.is_relative_to(runtime.input_root):
                raise CyToolError('AccessDenied', 'Relative input escaped its root')
        with runtime.condition:
            session = runtime.sessions[job['sessionId']]
            staged = input_directory(runtime, session)
            if not source.resolve().is_relative_to(staged):
                source = import_file(runtime, Principal(job['clientId']), job['sessionId'], str(source))['path']
        args[field] = str(source)
    return args


def export_job(runtime, principal, job_id, destination):
    with runtime.condition:
        job = runtime.get_job(principal, job_id)
        if job['state'] not in TERMINAL:
            raise CyToolError('Busy', 'Wait for the worker to finish before exporting')
        if job.get('artifactsDeleted'):
            raise CyToolError('MissingInput', 'Job artifacts have expired')
        source = runtime.workspace(job)
        base = Path(destination).expanduser()
        if not base.is_absolute() or base.resolve().is_relative_to(runtime.root):
            raise CyToolError('AccessDenied', 'Choose an absolute export destination outside the runtime')
        target = base.resolve() / (f'cysf-{job_id}-{uuid4().hex[:8]}')
        for child in source.rglob('*'):
            if child.is_symlink() or child.resolve() != child:
                raise CyToolError('AccessDenied', 'Job bundle contains a redirected path')
        try:
            shutil.copytree(source, target)
        except OSError:
            if target.exists():
                shutil.rmtree(target)
            raise

        def rebase(value):
            path = Path(value)
            return (
                str(target / path.relative_to(source)) if path.is_absolute() and path.is_relative_to(source) else value
            )

        return dict(jobId=job_id, directory=str(target), outputs=map_strings(job['outputs'], rebase))


def mesh_companions(source):
    if source.suffix.lower() == '.gltf':
        if source.stat().st_size > 16 * 1024**2:
            raise CyToolError('InputTooLarge', 'GLTF JSON exceeds 16 MiB')
        try:
            document = json.loads(source.read_text('utf-8-sig'))
        except (ValueError, UnicodeError):
            return []
        return [
            unquote(uri)
            for section in ('buffers', 'images')
            for item in document.get(section, [])
            if (uri := item.get('uri')) and not uri.startswith('data:')
        ]
    if source.suffix.lower() != '.obj':
        return []
    names = []
    with source.open(encoding='utf-8', errors='replace') as stream:
        for line in stream:
            if line.lstrip().lower().startswith('mtllib '):
                names.extend(line.split()[1:])
    for material in names[:]:
        file = (source.parent / material).resolve()
        if not file.is_relative_to(source.parent):
            raise CyToolError('AccessDenied', 'Material reference outside mesh folder')
        if not file.is_file():
            raise CyToolError('MissingInput', 'Missing mesh companion: ' + material)
        with file.open(encoding='utf-8', errors='replace') as stream:
            for line in stream:
                tokens = line.split()
                if len(tokens) > 1 and (
                    tokens[0].lower().startswith('map_') or tokens[0].lower() in ('bump', 'disp', 'decal', 'norm')
                ):
                    names.append(str(Path(material).parent / tokens[-1]))
    return names
