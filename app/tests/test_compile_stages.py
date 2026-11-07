import os
from pathlib import Path
import pytest
from cyshaderforge.project import ROOT
from cyshaderforge.tool import create_runtime
from test_runtime import wait


@pytest.mark.gpu
@pytest.mark.skipif(os.getenv('CYSF_GPU_TEST') != '1', reason='Explicit installed compiler/backend test')
@pytest.mark.parametrize('stage', ['mesh', 'amplification', 'ray-library'])
def test_compile_only_is_distinct_from_validated_experiment(tmp_path, stage):
    backend = os.getenv('CYSF_TEST_BACKEND', 'd3d12')
    file = ROOT / f'app/demo/compile/{stage}/project.{backend}.cysf.json'
    with create_runtime(tmp_path / 'runtime') as runtime:
        actor = runtime.authenticate(runtime.create_client('stage compilation')['token'])
        session = runtime.create_session(actor, temporary=False)['sessionId']
        job = wait(
            runtime,
            actor,
            runtime.submit(
                actor,
                session,
                'compile',
                {
                    'project': str(file),
                    'adapter': int(os.getenv('CYSF_TEST_ADAPTER', '0')),
                    'destination': str(tmp_path / 'compiled'),
                },
            ),
        )
        assert job['state'] == 'Completed', job.get('error')
        result = job['outputs']
        assert result['scope'] == 'compilation_only' and result['validated'] is False and result['benchmarked'] is False
        assert Path(result['artifact']).stat().st_size > 20
        assert not (tmp_path / 'compiled/history.sqlite3').exists()
        job = wait(runtime, actor, runtime.submit(actor, session, 'run', {'project': str(file)}))
        assert job['state'] == 'Failed' and 'Compile-only' in job['error']['message']
