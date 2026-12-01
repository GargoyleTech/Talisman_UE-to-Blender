"""Read a Rebirth NiagaraScript's serialized m_VfxParentEmitterScript reference.

The installed Rebirth USMAP identifies NiagaraScript property index 0 as
m_VfxParentEmitterScript. The six-byte unversioned property header accepted
here is the exact form observed in Aero Shot exports 10 and 15; it is not a
portable NiagaraScript decoder. This reports a serialized object reference,
not shader equivalence or a runtime shader fallback.
"""


import hashlib
import struct


_HEADER = bytes.fromhex('00 04 01 0a 01 03')


def parent_gpu_script(data, metadata):
    """Resolve the first property using the authenticated export import table."""
    digest = hashlib.sha256(data).hexdigest()
    if (metadata.get('classPath') != '/Script/Niagara.NiagaraScript'
            or metadata.get('bytes') != len(data)
            or metadata.get('sha256', '').lower() != digest):
        raise ValueError('metadata does not identify these NiagaraScript bytes')
    if len(data) < 10 or data[:6] != _HEADER:
        raise ValueError('unsupported NiagaraScript unversioned property prefix')
    package_index, = struct.unpack_from('<i', data, 6)
    if package_index >= 0:
        raise ValueError('expected an imported parent script reference')
    matches = [entry for entry in metadata.get('imports', [])
               if entry.get('packageIndex') == package_index]
    if len(matches) != 1 or matches[0].get("error"):
        raise ValueError('parent script import is missing or ambiguous')
    path = matches[0].get('path')
    if not isinstance(path, str) or ':GPUComputeScript' not in path:
        raise ValueError('parent import is not a resolved GPUComputeScript path')
    return {'property': 'm_VfxParentEmitterScript', 'property_index': 0,
            'offset': 6, 'package_index': package_index, 'path': path,
            'source_path': metadata.get('path'), 'source_export_index': metadata.get('index'),
            'source_sha256': digest,
            'provenance': 'Rebirth USMAP NiagaraScript property 0 and captured unversioned prefix',
            'limitation': 'Serialized reference only; shader compatibility and runtime behavior are unverified.'}
