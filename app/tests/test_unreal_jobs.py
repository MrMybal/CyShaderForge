import json
from pathlib import Path
import shutil
import pytest
from cyshaderforge.jobs import CyToolError
from cyshaderforge import unreal, unreal_jobs as jobs
from cyshaderforge.project import digest, write_json
from test_runtime import Context as BaseContext
from test_unreal import capture, Compiler


class Context(BaseContext):
    def progress(self, *args, **kwargs):
        pass


def index(root):
    root.mkdir(parents=True)
    for filename, flag, entry in [('pixel.usf', 'ps', 'MainPS'), ('vertex.usf', 'vs', 'MainVS')]:
        (root / filename).write_text(
            f'/* DIRECT COMPILE\n-directcompile -format=PCD3D_SM6 -entry={entry} -{flag}\nDIRECT COMPILE */\noriginal',
            encoding='utf8',
        )
    data = {
        'engine_version': '5.5.4-40574608+++UE5+Release-5.5',
        'material': '/Game/Test',
        'shader_types': [
            {'name': 'TestPS', 'family': 'material', 'stage': 'pixel'},
            {'name': 'TestVS', 'family': 'mesh_material', 'stage': 'vertex'},
        ],
        'vertex_factories': ['FLocalVertexFactory'],
        'debug_dumps': [
            {'file': 'pixel.usf', 'origin': '/Test/TestPS/0_aaaa/file.usf'},
            {'file': 'vertex.usf', 'origin': '/Test/FLocalVertexFactory/TestVS/2_bbbb/file.usf'},
        ],
    }
    write_json(root / 'index.json', data)
    return root / 'index.json'


class Worker(Compiler):
    def __init__(self):
        self.imports = 0
        self.fail = False
        self.cancel = False

    def run(self, context, p):
        if p.get('action') == 'ImportDebug':
            self.imports += 1
            if self.cancel:
                raise CyToolError('Cancelled', 'Synthetic cancellation')
            if self.fail:
                return {'ok': False, 'error': 'Synthetic import failure'}
            folder = Path(p['destination']).parent
            folder.mkdir(parents=True)
            root = capture(folder, p['family'], p['stage'])
            data = unreal.load_capture(root)
            data['selection'].update(
                shader_type=p['shader_type'],
                vertex_factory=p['vertex_factory'],
                permutation_id=p['permutation'],
                entry=p['entry'],
            )
            write_json(root / 'capture.json', data)
            return {'ok': True, 'directory': str(root), 'result': data, 'log': 'synthetic'}
        return super().run(context, p)


def test_inventory_filters_pagination_and_copied_ids(tmp_path):
    file = index(tmp_path / 'input')
    all = jobs.inventory(file)
    assert all['total'] == 2 and len({r['id'] for r in all['jobs']}) == 2
    page = jobs.inventory(file, limit=1)
    assert page['next_offset'] == 1
    assert jobs.inventory(file, offset=1, limit=1)['next_offset'] is None
    assert (
        jobs.inventory(file, stage='vertex', permutation=2)['jobs'][0]['selection']['vertex_factory']
        == 'FLocalVertexFactory'
    )
    assert jobs.inventory(file, family='material')['total'] == 1
    shutil.copytree(file.parent, tmp_path / 'copied')
    assert [r['id'] for r in all['jobs']] == [r['id'] for r in jobs.inventory(tmp_path / 'copied/index.json')['jobs']]


def test_invalid_and_escaping_entries_remain_visible_as_errors(tmp_path):
    file = index(tmp_path / 'input')
    data = json.loads(file.read_text())
    data['debug_dumps'].extend([{'file': '../escape.usf'}, {'file': 'absent.usf'}])
    write_json(file, data)
    result = jobs.inventory(file)
    assert result['total'] == 2 and len(result['errors']) == 2


def test_batch_snapshots_resume_skip_completed_and_portable_export(tmp_path):
    file = index(tmp_path / 'input')
    ids = [r['id'] for r in jobs.inventory(file)['jobs']]
    batch = tmp_path / 'batch'
    jobs.create_batch(file, ids, batch)
    shutil.rmtree(file.parent)
    worker = Worker()
    ctx = Context(tmp_path / 'job')
    first = jobs.run(ctx, batch, worker, 'engine', 'host', max_jobs=1)
    assert first['counts'] == {'compiled': 1, 'pending': 1} and not first['finished']
    second = jobs.run(ctx, batch, worker, 'engine', 'host')
    assert second['counts'] == {'compiled': 2} and second['finished'] and worker.imports == 2
    assert jobs.run(ctx, batch, worker, 'engine', 'host')['finished'] and worker.imports == 2
    jobs.export(batch, tmp_path / 'export')
    shutil.rmtree(batch)
    assert jobs.inspect(tmp_path / 'export')['finished']
    jobs.export(tmp_path / 'export', tmp_path / 'reexport')
    hashes = json.loads((tmp_path / 'reexport/checksums.json').read_text(encoding='utf8'))
    assert 'checksums.json' not in hashes and all(digest(tmp_path / 'reexport' / p) == sha for p, sha in hashes.items())
    path = tmp_path / 'export' / second['batch']['jobs'][0]['file']
    path.write_text('changed')
    with pytest.raises(ValueError, match='source changed'):
        jobs.inspect(tmp_path / 'export')


def test_failed_attempt_is_retained_and_retried_in_new_directory(tmp_path):
    file = index(tmp_path / 'input')
    ids = [r['id'] for r in jobs.inventory(file)['jobs'][:1]]
    batch = tmp_path / 'batch'
    jobs.create_batch(file, ids, batch)
    worker = Worker()
    worker.fail = True
    ctx = Context(tmp_path / 'job')
    result = jobs.run(ctx, batch, worker, 'engine', 'host')
    assert result['counts'] == {'error': 1}
    jobs.run(ctx, batch, worker, 'engine', 'host')
    assert worker.imports == 1
    worker.fail = False
    result = jobs.run(ctx, batch, worker, 'engine', 'host', retry_errors=True)
    attempts = result['batch']['jobs'][0]['attempts']
    assert len(attempts) == 2
    assert (
        attempts[0]['state'] == 'error'
        and attempts[1]['state'] == 'compiled'
        and attempts[0]['directory'] != attempts[1]['directory']
    )


@pytest.mark.parametrize('parameterized', [False, True])
def test_controlled_material_batch_keeps_asset_after_source_cleanup(tmp_path, parameterized):
    file = index(tmp_path / 'input')
    data = json.loads(file.read_text())
    data['shader_types'][0]['name'] = 'FCysfMaterialPreviewPS'
    data['debug_dumps'][0]['origin'] = '/Test/FCysfMaterialPreviewPS/0_aaaa/file.usf'
    from cyshaderforge.unreal_material_inputs import ASSET, DEFAULT, validate

    asset_path = ASSET if parameterized else '/Game/CysfDemo/M_Controlled'
    asset = file.parent / (asset_path.rsplit('/', 1)[1] + '.uasset')
    asset.write_bytes(b'synthetic material asset')
    data['material_context'] = {
        'asset_path': asset_path,
        'asset_file': asset.name,
        'asset_sha256': digest(asset),
        'shader_output_hash': 'a' * 40,
    }
    if parameterized:
        data['material_context']['input_suite'] = validate(DEFAULT)
    write_json(file, data)
    rows = jobs.inventory(file, shader_type='FCysfMaterialPreviewPS')['jobs']
    batch = tmp_path / 'batch'
    jobs.create_batch(file, [rows[0]['id']], batch)
    shutil.rmtree(file.parent)
    result = jobs.run(Context(tmp_path / 'job'), batch, Worker(), 'engine', 'host')
    assert result['counts'] == {'compiled': 1}
    attempt = result['batch']['jobs'][0]['attempts'][-1]
    cap = unreal.load_capture(batch / attempt['experiment'] / 'capture')
    assert cap['material_context']['asset_sha256'] == data['material_context']['asset_sha256']
    if parameterized:
        assert cap['material_context']['input_suite'] == DEFAULT
    jobs.export(batch, tmp_path / 'export')
    shutil.rmtree(batch)
    assert jobs.inspect(tmp_path / 'export')['finished']
    if parameterized:
        manifest = tmp_path / 'export/batch.json'
        original = manifest.read_text()
        changed = json.loads(original)
        changed['material_context']['input_suite']['cases'][0]['gain'] = 2
        write_json(manifest, changed)
        with pytest.raises(ValueError, match='context or inputs changed'):
            jobs.inspect(tmp_path / 'export')
        manifest.write_text(original, encoding='utf8')
    (tmp_path / 'export/material-assets' / asset.name).write_bytes(b'tampered')
    with pytest.raises(ValueError, match='batch material asset changed'):
        jobs.inspect(tmp_path / 'export')


def test_cancellation_is_saved_and_unknown_selection_is_rejected(tmp_path):
    file = index(tmp_path / 'input')
    ids = [r['id'] for r in jobs.inventory(file)['jobs'][:1]]
    with pytest.raises(ValueError, match='Unknown observed'):
        jobs.create_batch(file, ['a' * 64], tmp_path / 'unknown')
    batch = tmp_path / 'batch'
    jobs.create_batch(file, ids, batch)
    worker = Worker()
    worker.cancel = True
    with pytest.raises(CyToolError):
        jobs.run(Context(tmp_path / 'job'), batch, worker, 'engine', 'host')
    assert jobs.inspect(batch)['counts'] == {'error': 1}


@pytest.mark.parametrize('profile', ['point', 'mips', 'trilinear', 'array'])
def test_texture_dependencies_survive_batch_restart_and_are_immutable(tmp_path, profile):
    if profile == 'array':
        from test_unreal_arrays import state
    elif profile == 'trilinear':
        from test_unreal_trilinear import state
    elif profile == 'mips':
        from test_unreal_mips import state
    else:
        from test_unreal_texture import state
    shader = {
        'point': 'FCysfMaterialTexturePS',
        'mips': 'FCysfMaterialMipPS',
        'trilinear': 'FCysfMaterialTrilinearPS',
        'array': 'FCysfMaterialArrayPS',
    }[profile]
    file = index(tmp_path / 'input')
    data = json.loads(file.read_text())
    material = state(file.parent)
    data['material_context'] = material
    data['shader_types'][0]['name'] = shader
    data['debug_dumps'][0]['origin'] = '/Test/' + shader + '/0_aaaa/file.usf'
    write_json(file, data)
    row = jobs.inventory(file, shader_type=shader)['jobs'][0]
    batch = tmp_path / 'batch'
    jobs.create_batch(file, [row['id']], batch)
    shutil.rmtree(file.parent)
    result = jobs.run(Context(tmp_path / 'job'), batch, Worker(), 'engine', 'host')
    assert result['counts'] == {'compiled': 1}
    experiment = batch / result['batch']['jobs'][0]['attempts'][-1]['experiment']
    capture = unreal.load_capture(experiment / 'capture')
    assert len(capture['material_context']['dependencies']) == 2
    jobs.export(batch, tmp_path / 'export')
    shutil.rmtree(batch)
    assert jobs.inspect(tmp_path / 'export')['finished']
    manifest = tmp_path / 'export/batch.json'
    saved = manifest.read_text()
    changed = json.loads(saved)
    changed['material_context']['dependencies'][0]['address'] = 'clamp'
    write_json(manifest, changed)
    with pytest.raises(ValueError, match='context or inputs changed'):
        jobs.inspect(tmp_path / 'export')
    manifest.write_text(saved)
    resource = json.loads(saved)['material_context']['dependencies'][0]
    (tmp_path / 'export' / resource['texels_file']).write_bytes(b'tampered')
    with pytest.raises(ValueError, match='material dependency changed'):
        jobs.inspect(tmp_path / 'export')
