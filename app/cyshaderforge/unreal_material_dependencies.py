"""Snapshot and verify Material dependencies without importing Unreal types."""

import copy
from pathlib import Path
import shutil
from .project import confined, digest


def file_fields(context):
    yield context, 'asset_file', 'asset_sha256'
    for dependency in context.get('dependencies', []):
        yield dependency, 'asset_file', 'asset_sha256'
        yield dependency, 'texels_file', 'texels_sha256'


def verify(root, context, files=None):
    for row, path, sha in file_fields(context):
        if files is not None and files.get(row[path]) != row[sha]:
            raise ValueError('Material dependency is not retained in capture')
        if digest(confined(Path(root).resolve(), row[path])) != row[sha]:
            raise ValueError('Immutable material dependency changed')


def identity(context):
    result = copy.deepcopy(context)
    for row, path, _ in file_fields(result):
        row.pop(path, None)
    return result


def snapshot(context, source_root, target_root):
    result = copy.deepcopy(context)
    source_root = Path(source_root).resolve()
    target_root = Path(target_root).resolve()
    verify(source_root, result)
    originals = list(file_fields(result))
    for index, (row, path, sha) in enumerate(originals):
        source = confined(source_root, row[path])
        prefix = 'material-assets/'
        if index:
            prefix += 'resources/' + str(row['key']) + '/'
        row[path] = prefix + source.name
        target = confined(target_root, row[path])
        target.parent.mkdir(parents=True, exist_ok=True)
        if source != target:
            shutil.copyfile(source, target)
    return result
