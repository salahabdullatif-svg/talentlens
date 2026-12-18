"""Domain errors mapped to HTTP responses in api.app."""


class EngineError(Exception):
    status_code = 400
    code = "engine_error"

    def __init__(self, message: str, *, code: str | None = None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code


class DemoMode(EngineError):
    status_code = 409
    code = "demo_mode"


class VaultLocked(EngineError):
    status_code = 423
    code = "vault_locked"


class VaultNotInitialized(EngineError):
    status_code = 409
    code = "vault_not_initialized"


class VaultAlreadyInitialized(EngineError):
    status_code = 409
    code = "vault_already_initialized"


class InvalidPassword(EngineError):
    status_code = 401
    code = "invalid_password"


class UsernameRequired(EngineError):
    status_code = 422
    code = "username_required"


class Forbidden(EngineError):
    status_code = 403
    code = "forbidden"


class SyncError(EngineError):
    status_code = 409
    code = "sync_error"


class TooManyAttempts(EngineError):
    status_code = 429
    code = "too_many_attempts"

    def __init__(self, retry_after: int):
        super().__init__(f"Too many wrong passwords. Try again in {retry_after} seconds.")
        self.retry_after = retry_after


class WeakPassword(EngineError):
    status_code = 422
    code = "weak_password"


class SecretStoreUnavailable(EngineError):
    status_code = 503
    code = "keychain_unavailable"


class LLMNotConfigured(EngineError):
    status_code = 409
    code = "llm_not_configured"


class LocalOnlyMode(EngineError):
    status_code = 409
    code = "local_only_mode"


class SpendCapExceeded(EngineError):
    status_code = 402
    code = "spend_cap_exceeded"


class UnsanitizedPayload(EngineError):
    status_code = 500
    code = "unsanitized_payload"


class LLMCallFailed(EngineError):
    status_code = 502
    code = "llm_call_failed"
