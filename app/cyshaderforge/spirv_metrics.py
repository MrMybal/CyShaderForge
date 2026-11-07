"""Bounded static SPIR-V statistics, including UE's uncompressed Vulkan payload.

Instruction counts and byte size are diagnostics, never execution-time estimates.
This parses instruction boundaries; it is not a replacement for spirv-val.
"""

from collections import Counter
import hashlib
from pathlib import Path
import struct

MAGIC = b'\x03\x02\x23\x07'
LIMIT = 64 * 1024**2
NAMES = {
    0: 'Nop',
    5: 'Name',
    6: 'MemberName',
    8: 'Line',
    11: 'ExtInstImport',
    12: 'ExtInst',
    54: 'Function',
    56: 'FunctionEnd',
    57: 'FunctionCall',
    59: 'Variable',
    61: 'Load',
    62: 'Store',
    65: 'AccessChain',
    71: 'Decorate',
    87: 'ImageSampleImplicitLod',
    88: 'ImageSampleExplicitLod',
    89: 'ImageSampleDrefImplicitLod',
    90: 'ImageSampleDrefExplicitLod',
    91: 'ImageSampleProjImplicitLod',
    92: 'ImageSampleProjExplicitLod',
    93: 'ImageSampleProjDrefImplicitLod',
    94: 'ImageSampleProjDrefExplicitLod',
    95: 'ImageFetch',
    96: 'ImageGather',
    97: 'ImageDrefGather',
    98: 'ImageRead',
    99: 'ImageWrite',
    128: 'IAdd',
    129: 'FAdd',
    130: 'ISub',
    131: 'FSub',
    132: 'IMul',
    133: 'FMul',
    134: 'UDiv',
    135: 'SDiv',
    136: 'FDiv',
    137: 'UMod',
    138: 'SRem',
    139: 'SMod',
    140: 'FRem',
    141: 'FMod',
    148: 'Dot',
    169: 'Select',
    245: 'Phi',
    246: 'LoopMerge',
    247: 'SelectionMerge',
    248: 'Label',
    249: 'Branch',
    250: 'BranchConditional',
    251: 'Switch',
    252: 'Kill',
    253: 'Return',
    254: 'ReturnValue',
    255: 'Unreachable',
}


def _instructions(data):
    if len(data) < 20 or len(data) % 4 or len(data) > LIMIT or data[:4] != MAGIC:
        raise ValueError('Expected a bounded little-endian SPIR-V module')
    words = struct.unpack('<' + 'I' * (len(data) // 4), data)
    if words[4] != 0 or words[3] == 0 or words[1] >> 16 != 1:
        raise ValueError('Invalid SPIR-V header')
    at = 5
    ops = []
    while at < len(words):
        count = words[at] >> 16
        op = words[at] & 65535
        if count == 0 or at + count > len(words):
            raise ValueError('Truncated or zero-length SPIR-V instruction')
        ops.append((op, words[at + 1 : at + count]))
        at += count
    if sum(op == 54 for op, _ in ops) != sum(op == 56 for op, _ in ops):
        raise ValueError('Unbalanced SPIR-V function boundaries')
    return words, ops


def payload(data, encoding='spv'):
    if len(data) > LIMIT:
        raise ValueError('Shader artifact exceeds 64 MiB')
    if encoding == 'spv':
        _instructions(data)
        return data, 0
    if encoding != 'uncompressed_rhi_shader_code_v1':
        raise ValueError('Unsupported shader artifact encoding')
    # UE Vulkan writes a uint32 byte length immediately before the module.
    # Require a single complete framed module; do not infer its end from magic.
    matches = []
    at = data.find(MAGIC)
    while at >= 0:
        if at >= 4:
            length = struct.unpack_from('<I', data, at - 4)[0]
            if 20 <= length <= len(data) - at and length % 4 == 0:
                try:
                    code = data[at : at + length]
                    _instructions(code)
                    matches.append((code, at))
                except ValueError:
                    pass
        at = data.find(MAGIC, at + 4)
        if len(matches) > 1:
            raise ValueError('Ambiguous native Vulkan SPIR-V payload')
    if len(matches) != 1:
        raise ValueError('No complete length-prefixed SPIR-V payload in native artifact')
    return matches[0]


# Debug-only instructions: names, source text, line tables and processing notes.
# They never change execution, but DXC emits them by default, so renaming a
# local variable changes the module bytes while the executable stays the same.
DEBUG_OPS = {2, 3, 4, 5, 6, 7, 8, 317, 330}


def normalized_sha256(words, ops, imports):
    """Hash the module without debug-only instructions or NonSemantic sets."""
    nonsemantic = {i for i, name in imports.items() if name.startswith('NonSemantic.')}
    kept = list(words[:5])
    for op, args in ops:
        if op in DEBUG_OPS:
            continue
        if op == 11 and args and args[0] in nonsemantic:
            continue
        if op == 12 and len(args) >= 3 and args[2] in nonsemantic:
            continue
        kept.append(((len(args) + 1) << 16) | op)
        kept.extend(args)
    return hashlib.sha256(struct.pack('<' + 'I' * len(kept), *kept)).hexdigest()


def inspect_bytes(data, encoding='spv'):
    code, offset = payload(data, encoding)
    words, ops = _instructions(code)
    counts = Counter(op for op, _ in ops)
    imports = {}
    for op, args in ops:
        if op == 11 and len(args) > 1:
            name = (
                struct.pack('<' + 'I' * (len(args) - 1), *args[1:]).split(b'\0', 1)[0].decode('utf-8', errors='replace')
            )
            imports[args[0]] = name
    extensions = Counter((imports.get(args[2], 'unknown'), args[3]) for op, args in ops if op == 12 and len(args) >= 4)
    return {
        'schemaVersion': 1,
        'scope': 'static_spirv_metrics',
        'artifact_bytes': len(data),
        'spirv_bytes': len(code),
        'spirv_offset': offset,
        'sha256': hashlib.sha256(code).hexdigest(),
        'normalized_sha256': normalized_sha256(words, ops, imports),
        'version': str((words[1] >> 16) & 255) + '.' + str((words[1] >> 8) & 255),
        'instruction_count': len(ops),
        'function_count': counts[54],
        'texture_reads': sum(counts[op] for op in range(87, 99)),
        'loads': counts[61],
        'stores': counts[62],
        'loops': counts[246],
        'conditional_branches': counts[250],
        'extended_instructions': sum(extensions.values()),
        'opcodes': {NAMES.get(op, 'Op' + str(op)): n for op, n in sorted(counts.items())},
        'extensions': [{'set': name, 'instruction': op, 'count': n} for (name, op), n in sorted(extensions.items())],
        'performance_estimate': None,
        'validated': False,
    }


def inspect(path, encoding='spv'):
    p = Path(path)
    if p.stat().st_size > LIMIT:
        raise ValueError('Shader artifact exceeds 64 MiB')
    return inspect_bytes(p.read_bytes(), encoding)


def compare(before, after):
    return {
        'binary_identical': before['sha256'] == after['sha256'],
        'executable_identical': before.get('normalized_sha256') is not None
        and before.get('normalized_sha256') == after.get('normalized_sha256'),
        'delta': {
            key: after[key] - before[key]
            for key in (
                'spirv_bytes',
                'instruction_count',
                'texture_reads',
                'loads',
                'stores',
                'loops',
                'conditional_branches',
            )
        },
        'before': before,
        'after': after,
        'performance_estimate': None,
    }
