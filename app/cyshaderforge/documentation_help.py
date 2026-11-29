"""Local CyDoc routes shared by the desktop help button and F1."""

from pathlib import Path
from urllib.parse import quote
import webbrowser

from .app_paths import ROOT


TOPICS = {
    'project': 'desktop/project',
    'variants': 'experiments/history',
    'agent': 'assistant/operations',
    'options': 'installation/data',
    'coverage': 'pipelines/support',
    'unreal': 'unreal/capture',
    'memory': 'memory/recipes',
    'unreal_jobs': 'unreal/targets',
    'scene_suite': 'campaigns/desktop',
    'quest': 'unreal-android/apk',
    'quest_campaign': 'campaigns/android',
    'functions': 'functions/discovery',
    'assistant': 'assistant/chat',
}


def help_url(view='project', locale='en', root=ROOT):
    reader = Path(root).resolve() / 'Documentation' / 'Documentation.html'
    if not reader.is_file():
        raise FileNotFoundError(f'CyShaderForge help is missing: {reader}')
    language = locale if locale in ('en', 'fr') else 'en'
    topic = TOPICS.get(view, 'overview')
    route = '/'.join(quote(part, safe='') for part in (language, *topic.split('/')))
    return f'{reader.as_uri()}#/{route}'


def open_help(view='project', locale='en'):
    if not webbrowser.open(help_url(view, locale)):
        raise RuntimeError('Could not open local help in the default browser.')
