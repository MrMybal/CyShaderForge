"""Portable controlled Global cook eligibility; synthetic host data, no GPU claim."""

import json
import shutil
import struct
import pytest
from cyshaderforge import unreal, unreal_validation as host, unreal_cook_proof as proof
from cyshaderforge.unreal_overrides import package, install, rollback
from cyshaderforge.history import History
from cyshaderforge.project import digest, write_json
from test_unreal_validation import experiment, Host


def staged(tmp_path):
    context, root, vid = experiment(tmp_path)
    # Test fixtures normally mimic reconstructed dumps. An opaque native context is
    # sufficient here to exercise promotion; no synthetic context is a native proof.
    with History(root) as h:
        cap = h.setting('capture')
        cap['identity_codec'] = 'cysf-ue-input-v1'
        write_json(root / 'capture/capture.json', cap)
        h.set('capture', cap)
        h.set('capture_sha256', digest(root / 'capture/capture.json'))
    result = host.validate(context, root, vid, Host(), 'engine', 'host')
    output = tmp_path / 'package'
    unreal.stage(root, vid, output, validation_id=result['validation']['id'])
    return root, output


def test_controlled_promotion_retains_reference_and_survives_experiment_cleanup(tmp_path):
    root, output = staged(tmp_path)
    shutil.rmtree(root)
    value = proof.verify(output / 'evidence')
    assert value['passed'] and value['independent_cpu_oracle']
    manifest, checks = package(output)
    assert manifest['overrides'][0]['state'] == 'host_validated'
    project = tmp_path / 'host/Game.uproject'
    project.parent.mkdir()
    project.write_text('{}')
    result = install(output, project, manifest['overrides'][0]['engine_version'])
    assert result['installed'] and not result['cook_tested']
    assert rollback(project, result['transaction'])['restored']


def test_reindexed_false_controlled_readback_is_independently_rejected(tmp_path):
    _, output = staged(tmp_path)
    file = output / 'evidence/candidate/count-65.bin'
    values = list(struct.unpack('<129I', file.read_bytes()))
    values[0] ^= 1
    file.write_bytes(struct.pack('<129I', *values))
    receipt_file = output / 'evidence/candidate/validation.json'
    receipt = json.loads(receipt_file.read_text())
    receipt['cases'][4]['sha256'] = digest(file)
    write_json(receipt_file, receipt)
    with pytest.raises(ValueError, match='independent|readback|oracle'):
        proof.verify(output / 'evidence')
