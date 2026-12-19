"""Errors independent of transport and storage."""


class ApplicationError(Exception):
    """Failure of a use case."""

    code = "INTERNAL"


class IndexNotReady(ApplicationError):
    """The corpus has no published chunks."""

    code = "INDEX_NOT_READY"


class InvalidQuestion(ApplicationError):
    """The question was blank."""

    code = "BAD_REQUEST"


class CacheError(ApplicationError):
    """Cache is temporarily unavailable."""


class LLMError(ApplicationError):
    """Base failure reported by a generation adapter."""

    code = "LLM_UNAVAILABLE"


class LLMConfigError(LLMError):
    """Provider settings are absent or rejected."""

    code = "LLM_CONFIG"


class LLMTimeout(LLMError):
    """The request exceeded the configured time budget."""

    code = "LLM_TIMEOUT"


class LLMRateLimit(LLMError):
    """The provider declined the request due to its quota."""

    code = "LLM_RATE_LIMIT"


class LLMUnavailable(LLMError):
    """The provider could not complete the request."""

    code = "LLM_UNAVAILABLE"


class LLMInvalidResponse(LLMError):
    """The returned payload or citation set is invalid."""

    code = "LLM_INVALID_RESPONSE"


class InfrastructureError(ApplicationError):
    """An external resource cannot complete an operation."""

    code = "RESOURCE_UNAVAILABLE"
