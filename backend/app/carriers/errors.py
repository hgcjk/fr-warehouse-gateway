"""Unified carrier error classes (ADR 0003).

Adapters translate every carrier-specific failure (HTTP status, SOAP ``STAT`` code,
transport exception) into one of these, so business code never looks at a
carrier's raw error format.
"""

from __future__ import annotations


class CarrierError(Exception):
    """Base class. ``code`` is the carrier's own error code when there is one."""

    def __init__(self, carrier: str, message: str, code: str | None = None) -> None:
        super().__init__(f"[{carrier}] {message}" + (f" (code {code})" if code else ""))
        self.carrier = carrier
        self.message = message
        self.code = code


class RetryableError(CarrierError):
    """Transient: connection failure, connect timeout, 5xx, carrier 'service unavailable'."""


class RateLimitedError(RetryableError):
    """429: retry after ``retry_after`` seconds (None if the carrier did not say)."""

    def __init__(
        self, carrier: str, message: str, retry_after: float | None = None, code: str | None = None
    ) -> None:
        super().__init__(carrier, message, code)
        self.retry_after = retry_after


class PermanentError(CarrierError):
    """Retrying cannot help: 4xx, invalid parameters, business rejection."""


class CarrierDisabledError(PermanentError):
    """The channel is a stub in this version (Chronopost, DPD, GLS)."""

    def __init__(self, carrier: str) -> None:
        super().__init__(carrier, "carrier is not enabled in this version", "disabled")


class LookupNotSupportedError(PermanentError):
    """The carrier cannot look a label up by our reference; an unknown outcome needs a human."""


class CancelNotSupported(PermanentError):
    """The carrier has no online cancellation API; cancel the label in its back office.

    ADR 0006 still lets us mark the shipment cancelled locally, but records a note
    that a human must cancel the real label in the carrier's portal.
    """


class UnknownOutcomeError(CarrierError):
    """The create-label request was sent but no answer came back (read timeout).

    The label may or may not exist. Never retry blindly: look it up by reference
    first (ADR 0002).
    """
