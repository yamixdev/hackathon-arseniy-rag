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
    code = "LLM_UNAVAILABLE"


class LLMConfigError(LLMError):
    code = "LLM_CONFIG"


class LLMTimeout(LLMError):
    code = "LLM_TIMEOUT"


class LLMRateLimit(LLMError):
    code = "LLM_RATE_LIMIT"


class LLMUnavailable(LLMError):
    code = "LLM_UNAVAILABLE"


class LLMInvalidResponse(LLMError):
    code = "LLM_INVALID_RESPONSE"
