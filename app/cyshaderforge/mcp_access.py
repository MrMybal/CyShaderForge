"""Settings for the SDK's local HTTP access profiles."""

import os
from enum import StrEnum


class AccessProfile(StrEnum):
    FREE = 'free'
    LOCAL_CONTROLLED = 'local_controlled'
    TOKEN_ONLY = 'token_only'
    PROTECTED = 'protected_access'

    @property
    def requires_token(self):
        return self in (self.TOKEN_ONLY, self.PROTECTED)

    @property
    def controls_operations(self):
        return self in (self.LOCAL_CONTROLLED, self.PROTECTED)


def select_profile(runtime, explicit=None, legacy_preference=None):
    with runtime.condition:
        saved = runtime.store.all('settings').get('mcp-access', {}).get('profile')
    return AccessProfile(explicit or os.getenv('CYSF_MCP_PROFILE') or saved or legacy_preference or AccessProfile.FREE)


def save_profile(runtime, profile):
    with runtime.condition:
        runtime.store.put('settings', 'mcp-access', {'profile': str(profile)})
