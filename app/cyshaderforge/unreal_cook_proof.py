"""Portable CPU-oracle evidence for controlled Global Shader cook overrides."""

import json
from pathlib import Path
import shutil
from .project import digest, write_json
from . import unreal
from .unreal_validation import _check_receipt, verify_record

WORKLOADS = ('controlled_global_v1', 'controlled_runtime_global_v1')


def verify(root):
    root = Path(root)
    request = json.loads((root / 'request.json').read_text(encoding='utf-8-sig'))
    capture = unreal.load_capture(root / 'capture')
    if (
        request['workload_id'] not in WORKLOADS
        or request['context_id'] != capture['context_id']
        or request['engine_version'] != capture['engine_version']
    ):
        raise ValueError('Controlled cook proof context or workload changed')
    receipts = {}
    compilations = {}
    for role in ('baseline', 'candidate'):
        folder = root / 'inputs' / role
        compilation = json.loads((folder / 'compilation.json').read_text(encoding='utf-8-sig'))
        source_sha = digest(folder / 'source.hlsl')
        artifact_sha = digest(folder / 'shader.uebin')
        if (
            not compilation['compiled']
            or compilation['engine_version'] != capture['engine_version']
            or compilation['context_id'] != capture['context_id']
            or compilation['artifact_sha256'] != artifact_sha
            or compilation['candidate_sha256'] != source_sha
            or compilation.get('artifact_encoding') != 'uncompressed_rhi_shader_code_v1'
            or request[role]['source_sha256'] != source_sha
        ):
            raise ValueError('Controlled cook proof compilation/source/artifact changed')
        node = {'source_sha256': source_sha, 'result': {'compilation': compilation}}
        receipt = json.loads((root / role / 'validation.json').read_text(encoding='utf-8-sig'))
        if receipt['workload_id'] != request['workload_id'] or not _check_receipt(
            root / role, receipt, capture, node, root / 'capture'
        ):
            raise ValueError('Controlled cook proof GPU readbacks fail their independent CPU oracle')
        receipts[role] = receipt
        compilations[role] = compilation
    if request['baseline']['source_sha256'] != capture['files'][capture['source']]:
        raise ValueError('Controlled cook proof original source changed')
    if compilations['baseline']['bindings'] != compilations['candidate']['bindings']:
        raise ValueError('Controlled cook proof resource ABI changed')
    if any(
        receipts['baseline'].get(k) != receipts['candidate'].get(k)
        for k in ('hardware', 'backend', 'plugin_sha256', 'conditions')
    ):
        raise ValueError('Controlled cook proof reference and candidate environments differ')
    return {
        'passed': True,
        'workload_id': request['workload_id'],
        'independent_cpu_oracle': True,
        'scope': 'Controlled Global compute: seven exact uint32 CPU-oracle cases with 64 guard elements each. No general scene, runtime cook equivalence or performance claim.',
    }


def retain(history, capture, node, proof, destination):
    if proof['workload_id'] not in WORKLOADS or proof['state'] != 'passed':
        raise ValueError('A passing controlled Global compute proof is required')
    baseline = history.get(history.setting('baseline'))
    reference = next(
        (r for r in baseline['result'].get('host_validations', []) if r['id'] == proof.get('reference_validation_id')),
        None,
    )
    if not reference or reference['state'] != 'passed':
        raise ValueError('Controlled cook proof lacks its passing original validation')
    root = history.root if hasattr(history, 'root') else None
    if root is None:
        raise ValueError('History does not expose its experiment directory')
    verify_record(root, capture, baseline, reference)
    verify_record(root, capture, node, proof)
    destination = Path(destination)
    destination.mkdir(parents=True)
    shutil.copytree(Path(root) / 'capture', destination / 'capture')
    request = {
        'schemaVersion': 1,
        'workload_id': proof['workload_id'],
        'context_id': capture['context_id'],
        'engine_version': capture['engine_version'],
    }
    for role, variant, record in (('baseline', baseline, reference), ('candidate', node, proof)):
        shutil.copytree(record['directory'], destination / role)
        folder = destination / 'inputs' / role
        folder.mkdir(parents=True)
        shutil.copyfile(history.source_dir(variant['id']) / 'source.hlsl', folder / 'source.hlsl')
        artifact = Path(variant['result']['artifact'])
        shutil.copyfile(artifact, folder / 'shader.uebin')
        shutil.copyfile(artifact.parent / 'compilation.json', folder / 'compilation.json')
        request[role] = {
            'source_sha256': digest(folder / 'source.hlsl'),
            'artifact_sha256': digest(folder / 'shader.uebin'),
        }
    write_json(destination / 'request.json', request)
    return verify(destination)
