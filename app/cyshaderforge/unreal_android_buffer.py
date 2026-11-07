"""One-APK original/candidate/restored Global buffer trials with declared inputs."""

from .unreal_buffer_readbacks import verify, SHADER
from .unreal_compute_plan import validate as validate_plan
from .unreal_declared_compute import ComputeValidation, ROLES

WORKLOAD = 'unreal_android_buffer_compute_v1'
PROFILE = ComputeValidation(
    'buffer',
    SHADER,
    WORKLOAD,
    'android_buffer_validations',
    validate_plan,
    verify,
    'buffer_u32_multiply_add_xor_v1',
    'Declared Global uint32 input buffers, scalar cases, exact outputs and guards; process-local substitution and restored original only',
)
prepare_request = PROFILE.prepare_request
assess = PROFILE.assess
verify_record = PROFILE.verify_record
validate = PROFILE.validate
