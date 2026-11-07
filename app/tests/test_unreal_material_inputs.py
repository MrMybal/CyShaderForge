"""Multi-input Material evidence checks; synthetic GPU data, no hardware claim."""

import copy
import json
import struct
from pathlib import Path
import pytest
from cyshaderforge import unreal, unreal_validation as host, unreal_material_inputs as inputs
from cyshaderforge.memory import TransformationMemory
from cyshaderforge.project import write_json
from test_unreal_raster import experiment, RasterHost


@pytest.mark.parametrize(
    'attack', ['empty', 'duplicate', 'nonfinite', 'large', 'fraction', 'unknown', 'id', 'too_many']
)
def test_invalid_inputs_are_rejected(attack):
    suite = copy.deepcopy(inputs.DEFAULT)
    if attack == 'empty':
        suite['cases'] = []
    if attack == 'duplicate':
        suite['cases'].append(copy.deepcopy(suite['cases'][0]))
    if attack == 'nonfinite':
        suite['cases'][0]['gain'] = float('nan')
    if attack == 'large':
        suite['cases'][0]['color'][0] = 17
    if attack == 'fraction':
        suite['cases'][0]['gain'] = 0.1
    if attack == 'unknown':
        suite['oracle'] = 'arbitrary_graph'
    if attack == 'id':
        suite['cases'][0]['id'] = '../escape'
    if attack == 'too_many':
        suite['cases'] *= 7
    with pytest.raises(ValueError):
        inputs.validate(suite)


def test_oracle_quantizes_half_and_preserves_negative_hdr():
    suite = inputs.validate(inputs.DEFAULT)
    assert inputs.expected(suite['cases'][2]) == (0, 0, 0, 1)
    assert inputs.expected(suite['cases'][3]) == (3.5, 8.25, 17, 1)
    case = {'color': [15.9375] * 3, 'gain': 15.9375, 'bias': [0.0625] * 3}
    exact = 15.9375**2 + 0.0625
    assert inputs.expected(case)[0] == 254.0
    assert struct.unpack('<e', struct.pack('<e', exact))[0] == 254.125
    assert inputs.expected(case)[0] != exact


def test_default_only_specialization_rejected_on_other_inputs(tmp_path):
    ctx, root, vid = experiment(tmp_path, 'material_parameters', 'ignore parameters')
    result = host.validate(ctx, root, vid, RasterHost(), 'engine', 'host')
    assert not result['passed']
    cases = result['validation']['receipt']['cases']
    assert all(c['passed'] for c in cases if c['input_id'] == 'default')
    assert any(not c['passed'] for c in cases if c['input_id'] == 'hdr')
    assert TransformationMemory(tmp_path / 'memory').record(root, vid)['outcome'] == 'rejected_host_validation'


@pytest.mark.parametrize('attack', ['state', 'parameters', 'missing', 'duplicate', 'ignored', 'quantization'])
def test_forged_input_receipts_cannot_pass(tmp_path, attack):
    class FalseHost(RasterHost):
        def run(self, context, p):
            response = super().run(context, p)
            if p.get('action') == 'ValidateRaster':
                receipt = response['result']
                if attack == 'state':
                    receipt['material_state']['input_suite']['oracle'] = 'wrong'
                if attack == 'parameters':
                    receipt['cases'][0]['parameters'] = {**receipt['cases'][0]['parameters'], 'gain': 2}
                if attack == 'missing':
                    receipt['cases'] = receipt['cases'][:5]
                if attack == 'duplicate':
                    receipt['cases'][-1] = receipt['cases'][0]
                if attack == 'quantization':
                    receipt['oracle_quantization'] = 'nearest_even'
                if attack == 'ignored':
                    # Copy the default pixels and claim success for every input.
                    folder = Path(p['destination'])
                    from cyshaderforge.project import digest

                    for case in receipt['cases']:
                        file = folder / case['output']
                        file.write_bytes(struct.pack('<4f', 0.25, 0.5, 0.75, 1) * case['width'] * case['height'])
                        case['sha256'] = digest(file)
                write_json(Path(p['destination']) / 'validation.json', receipt)
            return response

    ctx, root, vid = experiment(tmp_path, 'material_parameters')
    with pytest.raises(ValueError):
        host.validate(ctx, root, vid, FalseHost(), 'engine', 'host')


def test_parameter_asset_selection_is_specific_and_inputs_are_immutable(tmp_path):
    _, root, _ = experiment(tmp_path, 'material_parameters')
    report = unreal.report(root)
    assert host.adapter_for(report['capture'])['id'] == inputs.WORKLOAD
    file = root / 'capture/capture.json'
    data = json.loads(file.read_text())
    data['material_context']['input_suite']['cases'][0]['gain'] = 2
    write_json(file, data)
    with pytest.raises(ValueError, match='manifest changed'):
        unreal.report(root)


def test_inexact_half_inputs_require_an_explicit_quantization_contract(tmp_path):
    from pathlib import Path

    ctx, root, vid = experiment(tmp_path, 'material_parameters')

    class MissingQuantization(RasterHost):
        def run(self, context, p):
            result = super().run(context, p)
            if p.get('action') == 'ValidateRaster':
                result['result'].pop('oracle_quantization')
                write_json(Path(p['destination']) / 'validation.json', result['result'])
            return result

    # Exact half inputs in early retained proofs remain independently verifiable.
    assert host.validate(ctx, root, vid, MissingQuantization(), 'engine', 'host')['passed']
    from cyshaderforge import unreal_raster

    cap = unreal.load_capture(root / 'capture')
    cap['material_context']['input_suite']['cases'][0].update(color=[15.9375] * 3, gain=15.9375, bias=[0.0625] * 3)
    record = unreal.report(root)['variants'][-1]['result']['host_validations'][-1]
    receipt = copy.deepcopy(record['receipt'])
    receipt['material_state']['input_suite'] = cap['material_context']['input_suite']
    with pytest.raises(ValueError, match='quantization is missing'):
        unreal_raster.check(Path(record['directory']), receipt, cap)
