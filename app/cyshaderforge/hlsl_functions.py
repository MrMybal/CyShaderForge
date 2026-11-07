"""Bounded lexical HLSL function discovery, fingerprints and call dependencies.

This deliberately does not claim compiler-level semantic equivalence. Exact token
matches and renaming/near matches are discovery results, never GPU qualification.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib
import json
import re

VERSION = 'cysf.hlsl-functions/1'
MAX_SOURCE_BYTES = 2 * 1024**2
MAX_FUNCTIONS = 4096
_IDENT = re.compile(r'^[A-Za-z_]\w*$')
_TYPE = re.compile(
    r'^(?:void|bool|int|uint|dword|float|half|double|min16float|min10float|min16int|min16uint|float16_t|int16_t|uint16_t|int64_t|uint64_t)(?:[1-4](?:x[1-4])?)?$'
)
_CONTROL = {'if', 'else', 'for', 'while', 'do', 'switch', 'case', 'return', 'sizeof', 'discard', 'break', 'continue'}
_QUALIFIERS = {
    'const',
    'static',
    'inline',
    'extern',
    'precise',
    'uniform',
    'in',
    'out',
    'inout',
    'row_major',
    'column_major',
    'groupshared',
    'globallycoherent',
    'export',
    'volatile',
}
_LEX = re.compile(
    r'''(?P<space>\s+)|(?P<comment>//[^\r\n]*|/\*[\s\S]*?\*/)|(?P<string>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|(?P<number>(?:0[xX][0-9a-fA-F]+(?:\.[0-9a-fA-F]*)?(?:[pP][+-]?\d+)?|(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?)[uUlLfFhH]*)|(?P<id>[A-Za-z_]\w*)|(?P<op>>>=|<<=|>>=|\+\+|--|&&|\|\||==|!=|<=|>=|\+=|-=|\*=|/=|%=|&=|\|=|\^=|<<|>>|::|##)|(?P<other>.)'''
)


@dataclass(frozen=True)
class Token:
    value: str
    start: int
    end: int


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, separators=(',', ':'), sort_keys=True).encode()
    ).hexdigest()


def lex(text):
    tokens = []
    directives = []
    warnings = []
    position = 0
    while position < len(text):
        if text[position] == '#' and not text[text.rfind('\n', 0, position) + 1 : position].strip():
            end = text.find('\n', position)
            if end < 0:
                end = len(text)
            while text[position:end].rstrip('\r').endswith('\\') and end < len(text):
                following = text.find('\n', end + 1)
                end = len(text) if following < 0 else following
            directive = text[position:end]
            if not re.match(r'#\s*(?:line\b|\d)', directive):
                directives.append(directive)
            position = end
            continue
        match = _LEX.match(text, position)
        if match is None:
            raise ValueError('Cannot tokenize HLSL')
        if text.startswith('/*', position) and match.lastgroup != 'comment':
            raise ValueError('Unclosed HLSL block comment')
        if text[position] in ('"', "'") and match.lastgroup != 'string':
            raise ValueError('Unclosed HLSL quoted literal')
        if match.lastgroup not in ('space', 'comment'):
            tokens.append(Token(match[0], position, match.end()))
        position = match.end()
    if directives:
        warnings.append(
            'Preprocessor directives retained in context; conditional branches and macros are not expanded.'
        )
    return tokens, directives, warnings


def _pairs(tokens):
    stack = []
    pairs = {}
    bad = False
    for i, token in enumerate(tokens):
        if token.value in ('(', '[', '{'):
            stack.append((token.value, i))
        elif token.value in (')', ']', '}'):
            expected = {')': '(', ']': '[', '}': '{'}[token.value]
            if stack and stack[-1][0] == expected:
                _, start = stack.pop()
                pairs[start] = i
            else:
                bad = True
    return pairs, bad or bool(stack)


def _without_attributes(values):
    result = []
    depth = 0
    for value in values:
        if value == '[':
            depth += 1
        if not depth:
            result.append(value)
        if value == ']':
            depth = max(0, depth - 1)
    return result


def _parameter_names(values):
    groups = []
    current = []
    depth = 0
    for value in values:
        if value == ',' and depth == 0:
            groups.append(current)
            current = []
            continue
        current.append(value)
        if value in ('(', '[', '<'):
            depth += 1
        if value in (')', ']', '>'):
            depth = max(0, depth - 1)
        if value == '>>':
            depth = max(0, depth - 2)
    groups.append(current)
    result = []
    for group in groups:
        # Identifiers inside template arguments, semantics, default expressions
        # and array dimensions do not name the parameter.
        depth = 0
        candidates = []
        for value in group:
            if value in (':', '=', '[') and depth == 0:
                break
            if value == '<':
                depth += 1
            elif value in ('>', '>>'):
                depth = max(0, depth - (2 if value == '>>' else 1))
            elif depth == 0 and _IDENT.fullmatch(value) and value not in _QUALIFIERS:
                candidates.append(value)
        if len(candidates) >= 2:
            result.append(candidates[-1])
    return result


def _renamed(values, name_index, parameter_start, parameter_end, body_start):
    names = {
        name: '$p' + str(i) for i, name in enumerate(_parameter_names(values[parameter_start + 1 : parameter_end]))
    }
    local_count = 0
    for i in range(body_start + 1, len(values) - 1):
        if values[i - 1] not in ('{', ';', '('):
            continue
        j = i
        while j < len(values) and values[j] in _QUALIFIERS:
            j += 1
        if j >= len(values) or not _IDENT.fullmatch(values[j]) or values[j] in _CONTROL:
            continue
        j += 1
        while j + 1 < len(values) and values[j] == '::' and _IDENT.fullmatch(values[j + 1]):
            j += 2
        if j < len(values) and values[j] == '<':
            depth = 1
            j += 1
            while j < len(values) and depth:
                depth += values[j] == '<'
                depth -= 1 if values[j] == '>' else 2 if values[j] == '>>' else 0
                j += 1
        if j + 1 < len(values) and _IDENT.fullmatch(values[j]) and values[j + 1] in ('=', ';', ',', '[', ')'):
            if values[j] not in names:
                names[values[j]] = '$v' + str(local_count)
                local_count += 1
    own = values[name_index]
    result = []
    for i, value in enumerate(values):
        member = (i > 0 and values[i - 1] in ('.', '::')) or (i < body_start and i > 0 and values[i - 1] == ':')
        if i == name_index or (value == own and not member and i + 1 < len(values) and values[i + 1] == '('):
            value = '$self'
        elif value in names and not member:
            value = names[value]
        result.append(value)
    return result


def _calls(values):
    result = Counter()
    for i, value in enumerate(values[:-1]):
        if values[i + 1] != '(' or not _IDENT.fullmatch(value) or value in _CONTROL or _TYPE.fullmatch(value):
            continue
        name = value
        j = i
        while j >= 2 and values[j - 1] in ('.', '::') and _IDENT.fullmatch(values[j - 2]):
            name = values[j - 2] + values[j - 1] + name
            j -= 2
        result[name] += 1
    return dict(sorted(result.items()))


def analyze(text, context=None):
    if len(text.encode('utf-8')) > MAX_SOURCE_BYTES:
        raise ValueError('HLSL analysis source exceeds 2 MiB')
    tokens, directives, warnings = lex(text)
    pairs, unbalanced = _pairs(tokens)
    if unbalanced:
        warnings.append('Unbalanced delimiters: discovery is partial; preprocess this source for complete coverage.')
    lines = [-1] + [m.start() for m in re.finditer('\n', text)]
    functions = []
    spans = []
    scope = []
    segment = 0
    i = 0
    while i < len(tokens):
        value = tokens[i].value
        if (
            value == '('
            and i > 0
            and i in pairs
            and _IDENT.fullmatch(tokens[i - 1].value)
            and tokens[i - 1].value not in _CONTROL
        ):
            close = pairs[i]
            body = close + 1
            if body < len(tokens) and tokens[body].value == ':':
                body += 1
                while body < len(tokens) and body - close < 128 and tokens[body].value not in ('{', ';', '='):
                    body += 1
            name_index = i - 1
            qualified = name_index
            while qualified >= 2 and tokens[qualified - 1].value == '::':
                qualified -= 2
            prefix = [t.value for t in tokens[segment:qualified]]
            clean = _without_attributes(prefix)
            valid = bool(clean) and all(
                v
                not in _CONTROL
                | {'=', 'cbuffer', 'tbuffer', 'register', 'typedef', 'struct', 'class', 'namespace', '.'}
                for v in clean
            )
            valid = valid and (':' not in clean) and (bool(_IDENT.fullmatch(clean[-1])) or clean[-1] in ('>', '>>'))
            if valid and body < len(tokens) and tokens[body].value == '{' and body in pairs:
                end = pairs[body]
                values = [t.value for t in tokens[segment : end + 1]]
                relative_name = name_index - segment
                renamed = _renamed(values, relative_name, i - segment, close - segment, body - segment)
                start = tokens[segment].start
                stop = tokens[end].end
                name = ''.join(t.value for t in tokens[qualified : name_index + 1])
                owner = '::'.join(s for s in scope if s)
                full_name = (owner + '::' if owner else '') + name
                functions.append(
                    {
                        'name': full_name,
                        'line': bisect_right(lines, start),
                        'end_line': bisect_right(lines, stop - 1),
                        'start': start,
                        'end': stop,
                        'signature': text[start : tokens[body].start].strip(),
                        'tokens': values,
                        'renamed_tokens': renamed,
                        'exact_id': fingerprint([VERSION, full_name, values]),
                        'renamed_id': fingerprint([VERSION, renamed]),
                        'calls': _calls([t.value for t in tokens[body + 1 : end]]),
                    }
                )
                spans.append((segment, end + 1))
                i = end + 1
                segment = i
                if len(functions) > MAX_FUNCTIONS:
                    raise ValueError('HLSL source exceeds 4096 discovered functions')
                continue
        if value == '{':
            pre = [t.value for t in tokens[segment:i]]
            scope.append(
                (''.join(pre[1:]) if pre[0] == 'namespace' else pre[1])
                if len(pre) >= 2 and pre[0] in ('namespace', 'struct', 'class')
                else ''
            )
            segment = i + 1
        elif value == '}':
            if scope:
                scope.pop()
            segment = i + 1
        elif value == ';':
            segment = i + 1
        i += 1
    outside = []
    previous = 0
    for start, end in spans:
        outside.extend(t.value for t in tokens[previous:start])
        previous = end
    outside.extend(t.value for t in tokens[previous:])
    ambient = fingerprint({'version': VERSION, 'globals': outside, 'directives': directives, 'context': context or {}})
    by_name = defaultdict(list)
    for f in functions:
        by_name[f['name']].append(f)
        if '::' in f['name']:
            by_name[f['name'].rsplit('::', 1)[1]].append(f)
    for f in functions:
        pending = [f]
        seen = set()
        external = set()
        visits = 0
        complete = True
        while pending:
            current = pending.pop()
            key = current['exact_id']
            if key in seen:
                continue
            seen.add(key)
            for call in current['calls']:
                visits += 1
                if visits > 32768:
                    complete = False
                    pending = []
                    break
                matches = by_name.get(call, []) if '.' not in call else []
                if matches:
                    pending.extend(matches)
                else:
                    external.add(call)
        f['dependency_ids'] = sorted(seen - {f['exact_id']})
        f['external_calls'] = sorted(external)
        f['dependency_context_id'] = fingerprint(
            [
                ambient,
                sorted(seen),
                sorted(external),
                complete,
                None if complete else hashlib.sha256(text.encode()).hexdigest(),
            ]
        )
        f['dependency_complete'] = complete and not unbalanced and not directives and not external
    return {
        'version': VERSION,
        'functions': functions,
        'warnings': warnings,
        'ambient_id': ambient,
        'source_sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(),
    }


def shingles(tokens):
    width = min(3, len(tokens))
    return (
        Counter(
            hashlib.blake2b('\x1f'.join(tokens[i : i + width]).encode(), digest_size=8).hexdigest()
            for i in range(len(tokens) - width + 1)
        )
        if width
        else Counter()
    )


def similarity(left, right):
    a = shingles(left)
    b = shingles(right)
    if not a or not b:
        return 0.0
    ordered = 2 * sum((a & b).values()) / (sum(a.values()) + sum(b.values()))
    ca, cb = Counter(left), Counter(right)
    bag = 2 * sum((ca & cb).values()) / (len(left) + len(right))
    return 0.6 * bag + 0.4 * ordered
