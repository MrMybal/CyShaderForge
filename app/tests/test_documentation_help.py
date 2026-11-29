import json
from pathlib import Path
from urllib.parse import unquote, urlsplit

from cyshaderforge.documentation_help import TOPICS, help_url


def test_file_url_encodes_unicode_spaces_and_hash(tmp_path):
    root = tmp_path / 'Essai été #1'
    reader = root / 'Documentation/Documentation.html'
    reader.parent.mkdir(parents=True)
    reader.touch()
    url = help_url('functions', 'fr', root)
    assert '%20' in url and '%23' in url and '%C3%A9' in url
    assert urlsplit(url).fragment == '/fr/functions/discovery'
    assert unquote(urlsplit(url).path).endswith('/Essai été #1/Documentation/Documentation.html')


def test_every_contextual_route_exists_in_both_exported_locales():
    root = Path(__file__).resolve().parents[2]
    data = json.loads((root / 'Documentation/DocData/manifest.json').read_text(encoding='utf-8'))
    pages = {(page['locale'], page['id']): page for page in data['pages']}
    for locale in ('en', 'fr'):
        for topic in TOPICS.values():
            page_id, anchor = topic.split('/')
            assert anchor in {heading['id'] for heading in pages[locale, page_id]['headings']}
    assert help_url('unknown', 'unknown', root).endswith('#/en/overview')
