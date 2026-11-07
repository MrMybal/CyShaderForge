"""Declared R32_UINT texture/mip cases through the shared native compute lifecycle."""

from .unreal_texture_readbacks import verify, SHADER
from .unreal_texture_plan import validate as validate_plan
from .unreal_declared_compute import ComputeValidation, ROLES

WORKLOAD = 'unreal_android_texture_compute_v1'
PROFILE = ComputeValidation(
    'texture',
    SHADER,
    WORKLOAD,
    'android_texture_validations',
    validate_plan,
    verify,
    'texture_r32_uint_mip_multiply_add_xor_v1',
    'Declared Global R32_UINT Texture2D mip loads, scalar cases and guarded uint32 outputs; process-local substitution and restored original only',
    ('id', 'count', 'width', 'height', 'mip_level', 'passed', 'failed_elements', 'guard_failures'),
)
prepare_request = PROFILE.prepare_request
assess = PROFILE.assess
verify_record = PROFILE.verify_record
validate = PROFILE.validate
