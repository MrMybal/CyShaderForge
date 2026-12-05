"""CyUI panel and background controller for the SDK Conversation service."""

import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from ctypes import byref, c_void_p
from pathlib import Path
from queue import Empty, SimpleQueue

from .cymcp import _EVENTS, encode, result
from .jobs import CyToolError

PROVIDERS = ('ollama', 'openai', 'anthropic', 'openrouter')
KEYS = {'openai': 'OPENAI_API_KEY', 'anthropic': 'ANTHROPIC_API_KEY', 'openrouter': 'OPENROUTER_API_KEY'}


def remote_servers(filename):
    if not filename:
        return []
    rows = json.loads(Path(filename).read_text(encoding='utf-8-sig'))
    if not isinstance(rows, list):
        raise ValueError('Remote MCP configuration must be an array')
    servers = []
    for row in rows:
        allowed = row.get('tools', {})
        if not isinstance(allowed, dict) or any(type(value) is not bool for value in allowed.values()):
            raise ValueError('List scriptable tools explicitly with true for read-only and false for a write')
        resources = row.get('resources', [])
        if not isinstance(resources, list) or any(not isinstance(uri, str) or not uri for uri in resources):
            raise ValueError('List explicitly authorized MCP resource URIs')
        if not allowed and not resources:
            raise ValueError('Choose at least one remote tool or resource')
        token_env = row.get('token_env')
        if token_env and not os.getenv(token_env):
            raise ValueError(f'Configure the environment variable {token_env} for its MCP server')
        if row.get('url'):
            server = dict(url=row['url'], token=os.getenv(token_env, '') if token_env else '')
        else:
            executable = Path(row['command'])
            if not executable.is_absolute() or not executable.is_file():
                raise ValueError('Use an absolute executable for a stdio MCP server')
            server = dict(command=str(executable), args=row.get('args', []))
        prefix = row['prefix']
        if not prefix.isascii() or not prefix.replace('_', '').isalnum():
            raise ValueError('Choose an ASCII letters/digits/underscore MCP prefix')
        servers.append(
            dict(
                prefix=prefix,
                tools=allowed,
                resources=resources,
                notifications=row.get('notifications', False),
                **server,
            )
        )
    return servers


def unreal_editor_server(filename):
    config = json.loads(Path(filename).read_text(encoding='utf-8-sig'))['mcpServers']['CyUEMCP']
    executable = Path(config['command'])
    args = config['args']
    if executable.name.lower() != 'cyuemcprelay.exe' or not executable.is_absolute() or not executable.is_file():
        raise ValueError('Choose a CyUEMCPSDK configuration with an installed CyUEMCPRelay.exe')
    if not isinstance(args, list) or len(args) != 2 or args[0] != '--editor' or not Path(args[1]).is_file():
        raise ValueError('Choose a configuration for a running CyUEMCPSDK editor connection')
    return {'prefix': 'editor', 'command': str(executable), 'args': args, 'tools': {}, 'discover': True}


class Conversation:
    def __init__(self, bridge, actor, settings):
        self.lib = bridge.lib
        self.handle = c_void_p()
        self.executor = None
        self.future = None
        self.rows = []
        self.pending = ''
        self.activity = ''
        self.error = ''
        self.connected = False
        self.can_write = 'read-only' not in actor.permissions
        self.events = SimpleQueue()
        self.receive = _EVENTS(lambda kind, data: self.events.put((kind.decode(), json.loads(data))))
        self.bridge = bridge  # Native handle stays valid through all callbacks.
        history_key = hashlib.sha256(encode([settings[key] for key in ('provider', 'endpoint', 'model')])).hexdigest()[
            :24
        ]
        native_options = dict(
            settings,
            key=os.getenv(KEYS.get(settings['provider'], ''), ''),
            history=str(bridge.runtime.root / 'chat' / actor.client_id / history_key),
            inline_bytes=bridge.options['inline_bytes'],
        )
        bridge.attach('chat-read', actor)
        bridge.attach('chat-write', actor)
        result(self.lib, self.lib.cysf_chat_new(bridge.handle, encode(native_options), byref(self.handle)))
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='CyShaderForge-chat')

    def connect(self):
        self.future = self.executor.submit(lambda: result(self.lib, self.lib.cysf_chat_open(self.handle)))
        self.activity = 'Connexion au fournisseur…'

    def send(self, text, allow_changes=False, attachment=None):
        if self.future or not self.connected:
            raise CyToolError('Busy', 'Wait for the connection or active response')
        self.pending, self.error, self.activity = '', '', 'Génération…'
        content = dict(text=text, attachment=str(Path(attachment).expanduser().resolve()) if attachment else '')
        self.lib.cysf_chat_reset_cancel(self.handle)
        self.future = self.executor.submit(
            lambda: result(
                self.lib,
                self.lib.cysf_chat_send(
                    self.handle, encode(content), int(allow_changes and self.can_write), self.receive
                ),
            )
        )

    def cancel(self):
        if self.future:
            self.lib.cysf_chat_cancel(self.handle)

    def poll(self):
        while True:
            try:
                kind, data = self.events.get_nowait()
            except Empty:
                break
            if kind == 'TextDelta':
                self.pending += data['text']
            elif kind == 'ToolStarted':
                self.activity = data['name']
            elif kind == 'ToolCompleted':
                self.activity = 'Génération…'
        if self.future and self.future.done():
            try:
                self.rows = self.future.result()
                self.connected = True
            except CyToolError as error:
                self.error = str(error)
                self.rows = result(self.lib, self.lib.cysf_chat_history(self.handle))
            self.pending, self.activity, self.future = '', '', None

    def close(self):
        self.cancel()
        self.executor.shutdown()
        self.lib.cysf_chat_close(self.handle)
        self.handle = None


def display_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return '\n'.join(part.get('text', '[Pièce jointe]') for part in content if isinstance(part, dict))
    return ''


class ChatPanel:
    def __init__(self, runtime, actor, remotes=None, unreal=None):
        self.runtime, self.actor, self.remotes = runtime, actor, remotes
        self.unreal = unreal or ''
        self.chat = None
        self.error = ''
        default = next((provider for provider, key in KEYS.items() if os.getenv(key)), 'ollama')
        provider = os.getenv('CYSF_CHAT_PROVIDER', default)
        self.provider = PROVIDERS.index(provider) if provider in PROVIDERS else 0
        self.endpoint = os.getenv('CYSF_CHAT_ENDPOINT', '')
        self.model = os.getenv('CYSF_CHAT_MODEL', '')
        self.context_kib = 256
        self.compact = True
        self.code_mode = os.getenv('CYSF_MCP_CODE_MODE', '1') == '1'
        self.allow_changes = False
        self.message = ''
        self.attachment = ''

    def close(self):
        if self.chat:
            self.chat.close()
            self.chat = None

    def open(self, restore=True):
        self.close()
        remotes = remote_servers(self.remotes)
        if self.unreal:
            remotes.append(unreal_editor_server(self.unreal))
        configuration = dict(
            provider=PROVIDERS[self.provider],
            endpoint=self.endpoint.strip(),
            model=self.model.strip(),
            context_bytes=max(0, self.context_kib) * 1024,
            compact=self.compact,
            code_mode=self.code_mode,
            restore=restore,
            remote=remotes,
        )
        self.chat = Conversation(self.runtime.native(), self.actor, configuration)
        self.chat.connect()

    def draw(self, i, c):
        chat = self.chat
        if chat:
            chat.poll()
        busy = bool(chat and chat.future)
        connected = bool(chat and chat.connected)
        i.begin_disabled(busy)
        _, self.provider = i.combo('Fournisseur', self.provider, list(PROVIDERS))
        _, self.endpoint = i.input_text('URL du fournisseur (facultative)', self.endpoint)
        _, self.model = i.input_text('Modèle (facultatif)', self.model)
        _, self.unreal = i.input_text('Configuration MCP Unreal (facultative)', self.unreal)
        _, self.context_kib = i.input_int('Contexte en Kio (0 = complet)', self.context_kib)
        _, self.compact = i.checkbox('Découvrir les outils à la demande', self.compact)
        _, self.code_mode = i.checkbox('Code Mode embarqué (compilation requise)', self.code_mode)
        if c.button('Connecter / restaurer'):
            self.perform(lambda: self.open())
        i.same_line()
        if c.button('Nouvelle conversation'):
            self.perform(lambda: self.open(restore=False))
        i.end_disabled()
        if self.error or (chat and chat.error):
            c.callout('error', self.error or chat.error)
        if busy and c.danger_button('Annuler'):
            chat.cancel()
        if chat and chat.activity:
            c.text_dim(chat.activity)
        i.begin_child('##assistant-transcript', c.dp2(-1, 280))
        if chat:
            for row in chat.rows:
                role = row.get('role')
                if role not in ('user', 'assistant'):
                    continue
                text = display_text(row.get('content'))
                if text:
                    c.text_dim('Vous' if role == 'user' else 'Assistant')
                    i.text_wrapped(text)
            if chat.pending:
                c.text_dim('Assistant')
                i.text_wrapped(chat.pending)
                i.set_scroll_here_y(1.0)
        i.end_child()
        i.begin_disabled(busy or not connected)
        c.text_dim('Message')
        _, self.message = i.input_text_multiline('##assistant-message', self.message, c.dp2(-1, 82))
        _, self.attachment = i.input_text('Chemin d’une pièce jointe (facultatif)', self.attachment)
        if 'read-only' not in self.actor.permissions:
            _, self.allow_changes = i.checkbox('Autoriser les modifications pour ce message', self.allow_changes)
        if c.primary_button('Envoyer') and (self.message.strip() or self.attachment.strip()):

            def send():
                chat.send(self.message, self.allow_changes, self.attachment.strip())
                self.message = self.attachment = ''
                self.allow_changes = False

            self.perform(send)
        i.end_disabled()

    def perform(self, action):
        try:
            action()
            self.error = ''
        except (CyToolError, ValueError, OSError, TypeError, KeyError) as error:
            self.error = str(error)
