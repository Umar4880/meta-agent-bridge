"""Flat Meta error taxonomy and declarative error mapping."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import GetCoreSchemaHandler
from pydantic_core import core_schema

from meta_agent_bridge.core.enums import Channel, Surface


class ErrorCategory(StrEnum):
    """Canonical Meta messaging error categories."""

    AUTH = "auth"
    PERMISSION = "permission"
    RATE_LIMIT = "rate_limit"
    WINDOW_EXPIRED = "window_expired"
    INVALID_PARAM = "invalid_param"
    MEDIA_ERROR = "media_error"
    RECIPIENT_UNREACHABLE = "unreachable"
    TEMPORARY = "temporary"
    NETWORK = "network"
    UNKNOWN = "unknown"


# Single declarative mapping: (surface | None, code, subcode | None) -> (category, retryable)
ERROR_MAP: dict[tuple[Surface | None, int, int | None], tuple[ErrorCategory, bool]] = {
    # Auth
    (None, 190, None): (ErrorCategory.AUTH, False),
    (None, 102, None): (ErrorCategory.AUTH, False),
    (None, 463, None): (ErrorCategory.AUTH, False),
    (None, 467, None): (ErrorCategory.AUTH, False),
    # Permission (200-299 populated below)
    (None, 10, None): (ErrorCategory.PERMISSION, False),
    (Surface.WHATSAPP, 131005, None): (ErrorCategory.PERMISSION, False),
    # Customer service / 24h window expired
    (Surface.WHATSAPP, 131047, None): (ErrorCategory.WINDOW_EXPIRED, False),
    (None, 10, 2018278): (ErrorCategory.WINDOW_EXPIRED, False),
    (Surface.MESSENGER, 551, 1545041): (ErrorCategory.WINDOW_EXPIRED, False),
    # Rate limits
    (None, 4, None): (ErrorCategory.RATE_LIMIT, True),
    (None, 17, None): (ErrorCategory.RATE_LIMIT, True),
    (None, 32, None): (ErrorCategory.RATE_LIMIT, True),
    (None, 613, None): (ErrorCategory.RATE_LIMIT, True),
    (None, 80004, None): (ErrorCategory.RATE_LIMIT, True),
    (None, 80007, None): (ErrorCategory.RATE_LIMIT, True),
    (Surface.WHATSAPP, 130429, None): (ErrorCategory.RATE_LIMIT, True),
    (Surface.WHATSAPP, 131048, None): (ErrorCategory.RATE_LIMIT, True),
    (Surface.WHATSAPP, 131056, None): (ErrorCategory.RATE_LIMIT, True),
    # Invalid parameters / deprecated tags
    (None, 100, None): (ErrorCategory.INVALID_PARAM, False),
    (Surface.WHATSAPP, 131008, None): (ErrorCategory.INVALID_PARAM, False),
    (Surface.WHATSAPP, 131009, None): (ErrorCategory.INVALID_PARAM, False),
    # Media errors
    (Surface.WHATSAPP, 131051, None): (ErrorCategory.MEDIA_ERROR, False),
    (Surface.WHATSAPP, 131052, None): (ErrorCategory.MEDIA_ERROR, False),
    (Surface.WHATSAPP, 131053, None): (ErrorCategory.MEDIA_ERROR, False),
    # Recipient unreachable / opt-out / blocked
    (None, 551, None): (ErrorCategory.RECIPIENT_UNREACHABLE, False),
    (Surface.WHATSAPP, 131026, None): (ErrorCategory.RECIPIENT_UNREACHABLE, False),
    (Surface.WHATSAPP, 131030, None): (ErrorCategory.RECIPIENT_UNREACHABLE, False),
    (Surface.WHATSAPP, 131049, None): (ErrorCategory.RECIPIENT_UNREACHABLE, False),
    (Surface.WHATSAPP, 131050, None): (ErrorCategory.RECIPIENT_UNREACHABLE, False),
    # Temporary / transient Meta errors
    (None, 1, None): (ErrorCategory.TEMPORARY, True),
    (None, 2, None): (ErrorCategory.TEMPORARY, True),
    (Surface.WHATSAPP, 131000, None): (ErrorCategory.TEMPORARY, True),
    (Surface.WHATSAPP, 131016, None): (ErrorCategory.TEMPORARY, True),
    **{(None, code, None): (ErrorCategory.PERMISSION, False) for code in range(200, 300)},
}

HTTP_STATUS_ERROR_MAP: dict[int, tuple[ErrorCategory, bool]] = {
    400: (ErrorCategory.INVALID_PARAM, False),
    401: (ErrorCategory.AUTH, False),
    403: (ErrorCategory.PERMISSION, False),
    404: (ErrorCategory.INVALID_PARAM, False),
    429: (ErrorCategory.RATE_LIMIT, True),
    500: (ErrorCategory.TEMPORARY, True),
    502: (ErrorCategory.TEMPORARY, True),
    503: (ErrorCategory.TEMPORARY, True),
    504: (ErrorCategory.TEMPORARY, True),
}


def classify_error(
    surface: Surface,
    code: int | None = None,
    subcode: int | None = None,
    http_status: int | None = None,
) -> tuple[ErrorCategory, bool]:
    """Classify a Meta error into `(ErrorCategory, retryable)` using declarative maps.

    Args:
        surface: The Meta API surface where the error occurred.
        code: Meta error `code`, if present.
        subcode: Meta error `error_subcode`, if present.
        http_status: HTTP response status code, if present.

    Returns:
        A tuple of `(ErrorCategory, retryable)`.
    """
    if code is not None:
        lookup_keys: tuple[tuple[Surface | None, int, int | None], ...] = (
            (surface, code, subcode),
            (surface, code, None),
            (None, code, subcode),
            (None, code, None),
        )
        for key in lookup_keys:
            if key in ERROR_MAP:
                return ERROR_MAP[key]

    if http_status is not None:
        if http_status in HTTP_STATUS_ERROR_MAP:
            return HTTP_STATUS_ERROR_MAP[http_status]
        if 500 <= http_status < 600:
            return (ErrorCategory.TEMPORARY, True)

    return (ErrorCategory.UNKNOWN, False)


class MetaError(Exception):
    """Base exception for all Meta API, transport, compilation, and verification errors."""

    def __init__(
        self,
        *,
        category: ErrorCategory,
        channel: Channel,
        message: str,
        code: int | None = None,
        subcode: int | None = None,
        http_status: int | None = None,
        fbtrace_id: str | None = None,
        retryable: bool = False,
        retry_after: float | None = None,
        delivery_ambiguous: bool = False,
    ) -> None:
        """Initialize a MetaError.

        Args:
            category: Normalized error category.
            channel: Canonical channel where the error occurred.
            message: Human-readable error message without secrets or PII.
            code: Meta Graph API error code, if any.
            subcode: Meta Graph API error subcode, if any.
            http_status: HTTP status code, if any.
            fbtrace_id: Meta trace identifier for support diagnostics.
            retryable: Whether the caller may safely retry the operation.
            retry_after: Suggested delay in seconds from `Retry-After` header.
            delivery_ambiguous: Whether the request may have reached Meta before failing.
        """
        super().__init__(message)
        self.category = category
        self.channel = channel
        self.message = message
        self.code = code
        self.subcode = subcode
        self.http_status = http_status
        self.fbtrace_id = fbtrace_id
        self.retryable = retryable
        self.retry_after = retry_after
        self.delivery_ambiguous = delivery_ambiguous

    def to_dict(self) -> dict[str, Any]:
        """Serialize this error into a JSON-safe dictionary."""
        return {
            "category": self.category.value,
            "channel": self.channel.value,
            "message": self.message,
            "code": self.code,
            "subcode": self.subcode,
            "http_status": self.http_status,
            "fbtrace_id": self.fbtrace_id,
            "retryable": self.retryable,
            "retry_after": self.retry_after,
            "delivery_ambiguous": self.delivery_ambiguous,
            "error_type": type(self).__name__,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MetaError:
        """Reconstruct a `MetaError` (or convenience subclass) from a dictionary.

        Args:
            data: Serialized error payload created by `to_dict()`.

        Returns:
            An instance of `MetaError` or its matching convenience subclass.
        """
        category = ErrorCategory(str(data["category"]))
        channel = Channel(str(data["channel"]))
        error_type = data.get("error_type")
        target_cls: type[MetaError]
        if error_type == SignatureVerificationError.__name__:
            target_cls = SignatureVerificationError
        else:
            target_cls = _CATEGORY_CLASS_MAP.get(category, MetaError)

        return target_cls(
            category=category,
            channel=channel,
            message=str(data["message"]),
            code=int(data["code"]) if data.get("code") is not None else None,
            subcode=int(data["subcode"]) if data.get("subcode") is not None else None,
            http_status=int(data["http_status"]) if data.get("http_status") is not None else None,
            fbtrace_id=str(data["fbtrace_id"]) if data.get("fbtrace_id") is not None else None,
            retryable=bool(data.get("retryable", False)),
            retry_after=float(data["retry_after"]) if data.get("retry_after") is not None else None,
            delivery_ambiguous=bool(data.get("delivery_ambiguous", False)),
        )

    @classmethod
    def from_meta_payload(
        cls,
        *,
        surface: Surface,
        payload: dict[str, Any] | None,
        http_status: int | None = None,
        retry_after: float | None = None,
        fallback_message: str = "Meta API request failed",
    ) -> MetaError:
        """Build a typed `MetaError` from a Meta Graph API error JSON envelope.

        Args:
            surface: Meta surface that returned the error.
            payload: Parsed JSON response body, if available.
            http_status: HTTP status code returned by Meta.
            retry_after: Parsed `Retry-After` header in seconds.
            fallback_message: Fallback message if the payload lacks an error message.

        Returns:
            A `MetaError` or convenience subclass instance.
        """
        err_obj = payload.get("error") if isinstance(payload, dict) else None
        if not isinstance(err_obj, dict):
            err_obj = {}

        raw_code = err_obj.get("code")
        code = (
            int(raw_code)
            if isinstance(raw_code, int) and not isinstance(raw_code, bool)
            else None
        )
        raw_subcode = err_obj.get("error_subcode")
        subcode = (
            int(raw_subcode)
            if isinstance(raw_subcode, int) and not isinstance(raw_subcode, bool)
            else None
        )
        raw_trace = err_obj.get("fbtrace_id")
        fbtrace_id = str(raw_trace) if raw_trace is not None else None
        raw_msg = err_obj.get("message")
        message = str(raw_msg) if raw_msg else fallback_message

        category, retryable = classify_error(
            surface=surface,
            code=code,
            subcode=subcode,
            http_status=http_status,
        )
        target_cls = _CATEGORY_CLASS_MAP.get(category, MetaError)
        return target_cls(
            category=category,
            channel=surface.channel,
            message=message,
            code=code,
            subcode=subcode,
            http_status=http_status,
            fbtrace_id=fbtrace_id,
            retryable=retryable,
            retry_after=retry_after,
        )

    @classmethod
    def __get_pydantic_core_schema__(
        cls,
        _source_type: Any,
        _handler: GetCoreSchemaHandler,
    ) -> core_schema.CoreSchema:
        """Enable native Pydantic v2 serialization and validation for MetaError."""

        def _validate(value: Any) -> MetaError:
            if isinstance(value, MetaError):
                return value
            if isinstance(value, dict):
                return MetaError.from_dict(value)
            msg = f"Expected MetaError or dict, got {type(value).__name__}"
            raise ValueError(msg)

        python_schema = core_schema.no_info_plain_validator_function(_validate)
        return core_schema.json_or_python_schema(
            json_schema=python_schema,
            python_schema=python_schema,
            serialization=core_schema.plain_serializer_function_ser_schema(
                lambda err: err.to_dict(),
                info_arg=False,
                return_schema=core_schema.dict_schema(),
            ),
        )

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(category={self.category.value!r}, "
            f"channel={self.channel.value!r}, code={self.code!r}, "
            f"subcode={self.subcode!r}, http_status={self.http_status!r}, "
            f"retryable={self.retryable!r})"
        )


class AuthError(MetaError):
    """Authentication token expired, revoked, or invalid."""


class RateLimitError(MetaError):
    """Meta API rate limit or throughput cap reached."""


class WindowExpiredError(MetaError):
    """24-hour customer service messaging window is closed."""


class SignatureVerificationError(AuthError):
    """Webhook HMAC signature or hub.verify_token validation failed."""


_CATEGORY_CLASS_MAP: dict[ErrorCategory, type[MetaError]] = {
    ErrorCategory.AUTH: AuthError,
    ErrorCategory.RATE_LIMIT: RateLimitError,
    ErrorCategory.WINDOW_EXPIRED: WindowExpiredError,
}
