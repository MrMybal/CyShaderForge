"""Import retained real reports without rerunning GPU measurements or Unreal."""

import argparse
from pathlib import Path
from cyshaderforge.history import History
from cyshaderforge.memory import TransformationMemory
from cyshaderforge.project import ROOT, digest, write_json


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--destination', type=Path, required=True)
    args = parser.parse_args()
    destination = args.destination.resolve()
    if destination.exists():
        raise ValueError('Use a new qualification directory')
    memory = TransformationMemory(destination / 'memory')
    imports = []
    recipe = {
        'key': 'unroll-v1',
        'title': 'Dérouler une boucle entière de 32 itérations',
        'strategy': 'loop_unroll',
        'recipe': 'Remplacer [loop] par [unroll] sur la boucle fixe de 32 lectures du stencil entier, sans modifier le corps ni les gardes.',
        'preconditions': [
            'Boucle de 32 itérations connue à la compilation',
            'Même ordre des opérations uint et mêmes accès circulaires',
            'Respecter les contraintes du projet',
        ],
        'scope': {'mode': 'standalone', 'stage': 'compute'},
    }
    write_json(destination / 'unroll-recipe.json', recipe)
    for relative in ('nvidia', 'amd', 'vulkan/nvidia', 'vulkan/amd'):
        root = ROOT / 'data/reports' / relative / 'experiment'
        original = digest(root / 'history.sqlite3')
        with History(root, writable=False) as h:
            baseline = h.get(h.setting('baseline'))
            nodes = [v for v in h.variants() if v['parent'] and v['status'].startswith('valid_')]
            node = nodes[0]
            source = h.setting('project')['source']['file']
            before = (h.source_dir(baseline['id']) / source).read_text(encoding='utf8')
            after = (h.source_dir(node['id']) / source).read_text(encoding='utf8')
            assert before.replace('[loop]', '[unroll]') == after
            bad = next(v for v in h.variants() if v['status'] == 'rejected_validation')
        result = memory.record(root, node['id'], recipe)
        assert not memory.record(root, node['id'], recipe)['recorded']
        imports.append(
            {
                'experiment': str(root),
                'variant': node['id'],
                'outcome': result['outcome'],
                'evidence_id': result['evidence_id'],
                'history_sha256': original,
            }
        )
        rejected = memory.record(root, bad['id'])
        imports.append(
            {
                'experiment': str(root),
                'variant': bad['id'],
                'outcome': rejected['outcome'],
                'evidence_id': rejected['evidence_id'],
            }
        )
        assert digest(root / 'history.sqlite3') == original
    for case in ('global', 'material-pixel', 'mesh-vertex'):
        root = ROOT / 'data/reports/unreal55/compile-matrix' / case / 'export/experiment'
        if not root.exists():
            raise ValueError('Missing retained report ' + str(root))
        original = digest(root / 'history.sqlite3')
        with History(root, writable=False) as h:
            nodes = [v for v in h.variants() if v['parent']]
        for node in nodes:
            result = memory.record(root, node['id'])
            imports.append(
                {
                    'experiment': str(root),
                    'variant': node['id'],
                    'outcome': result['outcome'],
                    'evidence_id': result['evidence_id'],
                }
            )
        assert digest(root / 'history.sqlite3') == original
    exported = memory.export(destination / 'dataset')
    summary = {
        'schemaVersion': 1,
        'scope': 'Import of retained historical measurements only; no new GPU/Unreal run and no new performance claim',
        'memory': str(memory.root),
        'imports': imports,
        'retrieval': memory.search(query='32', limit=5),
        'dataset': exported,
        'source_histories_unchanged': True,
    }
    write_json(destination / 'qualification.json', summary)
    print('Saved ' + str(destination / 'qualification.json'))


if __name__ == '__main__':
    main()
