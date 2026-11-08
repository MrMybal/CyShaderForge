"""Platform rules: source rewrites the Unreal hook applies to every matching compile job.

A rule is not tied to one captured shader. The hook applies it, at compile or cook time,
to every preprocessed job of the shader formats listed in that platform's rule file
(``Config/CyShaderForge/Rules/<ShaderFormat>.json``), so each platform has its own,
separate set. This module is the reference implementation used offline (native batch
validation, tests). ``CyShaderForgeRules.cpp`` must make the same decision on the same text.

A rule either rewrites the source or returns it unchanged with a reason: a missing or
ambiguous anchor never produces a partial edit.
"""

from __future__ import annotations

import re

MARKER = '/* CyShaderForge rule {rule}: removed */'


def _main_start(source: str) -> int:
    starts = [m.start() for m in re.finditer(r'(?m)^void Main\s*\(', source)]
    return starts[-1] if len(starts) == 1 else -1


def _has_word(text: str, word: str) -> bool:
    return re.search(r'(?<![A-Za-z0-9_])' + re.escape(word) + r'(?![A-Za-z0-9_])', text) is not None


def strip_directional_light(source: str) -> tuple[str, str | None]:
    """Remove the directional light evaluation from a mobile base pass pixel shader.

    For a target where no Stationary or Movable directional light ever exists (Beyond on
    Quest: everything is Static and baked), Unreal binds a zeroed MobileDirectionalLight
    buffer (black colour, zero direction, zero scales). The call then adds exactly zero.
    Removing it also removes the CSM lookup and the static shadow terms it contains.
    """
    main = _main_start(source)
    if main < 0:
        return source, 'no single Main'
    call = '\tAccumulateDirectionalLighting(GBuffer,'
    first = source.find(call, main)
    if first < 0:
        return source, 'no directional light call in Main'
    if source.find(call, first + 1) >= 0:
        return source, 'several directional light calls in Main'
    start = first + 1
    end = source.find(';', start)
    if end < 0 or '\n' in source[start:end]:
        return source, 'directional light call is not a single-line statement'
    rest = source[end + 1 :]
    for name in ('DirectionalLightShadow', 'DynamicShadowFactors'):
        if _has_word(rest, name):
            return source, f'{name} is used after the directional light call'
    marker = MARKER.format(rule='strip-directional-light')
    return source[:start] + marker + source[end + 1 :], None


RULES = {'strip-directional-light': strip_directional_light}
SHADER_TYPE_PREFIX = {'strip-directional-light': 'TMobileBasePassPS'}


def apply(rule: str, source: str, shader_type: str) -> tuple[str, str | None]:
    """Return (text, reason). ``reason`` is None when the rule rewrote the source."""
    if rule not in RULES:
        return source, f'unknown rule {rule}'
    if not shader_type.startswith(SHADER_TYPE_PREFIX[rule]):
        return source, 'shader type not covered'
    return RULES[rule](source)
