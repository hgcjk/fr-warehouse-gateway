"""CarrierAdapter: the one interface every channel implements (module 3).

Business code only sees these types; whether a channel is a real API, a mock
service or a stub is an adapter detail.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

import httpx

from app.carriers.errors import (
    CancelNotSupported,
    CarrierError,
    LookupNotSupportedError,
    PermanentError,
    RateLimitedError,
    RetryableError,
    UnknownOutcomeError,
)
from app.rating.pipeline import Parcel, Quote, Unavailable, rate_service
from app.rating.tariffs import ServiceTariff
from app.rating.zones import Zone

# ADR 0003: connect 3 s, read 10 s.
DEFAULT_TIMEOUT = httpx.Timeout(10.0, connect=3.0)


@dataclass(frozen=True)
class Address:
    name: str
    line1: str
    postcode: str
    city: str
    country: str = "FR"
    company: str | None = None
    phone: str | None = None
    email: str | None = None


@dataclass(frozen=True)
class LabelRequest:
    reference: str  # our shipment reference; identical on every retry (ADR 0002)
    service: str  # e.g. "colissimo_home", "mondial_relay_pickup"
    sender: Address
    recipient: Address
    parcel: Parcel
    pickup_point_id: str | None = None
    ship_date: date | None = None


@dataclass(frozen=True)
class Label:
    carrier: str
    reference: str
    tracking_number: str
    label_url: str | None = None
    label_pdf: bytes | None = None


@dataclass(frozen=True)
class TrackingEvent:
    occurred_at: datetime
    code: str
    label: str


@dataclass(frozen=True)
class PickupPoint:
    id: str
    name: str
    address: str
    postcode: str
    city: str
    country: str = "FR"
    latitude: Decimal | None = None
    longitude: Decimal | None = None
    opening_hours: dict[str, str] = field(default_factory=dict)


class CarrierAdapter(ABC):
    """Interface for one carrier. Subclasses set ``code`` and implement the abstract methods."""

    code: str
    label_enabled: bool = True

    def quote(
        self, tariffs: Iterable[ServiceTariff], parcel: Parcel, zone: Zone, on: date
    ) -> list[Quote | Unavailable]:
        """Rate this carrier's services with the shared rating engine (module 1)."""
        return [rate_service(t, parcel, zone, on) for t in tariffs if t.carrier == self.code]

    @abstractmethod
    def create_label(self, request: LabelRequest) -> Label:
        """Create a label. Raises a CarrierError subclass on failure.

        A read timeout raises UnknownOutcomeError: the label may exist.
        """

    def find_label(self, reference: str) -> Label | None:
        """Look a label up by our reference (used to settle an unknown outcome).

        Returns None only when the carrier confirms there is no such label.
        """
        raise LookupNotSupportedError(self.code, "lookup by reference is not supported")

    def cancel_label(self, reference: str, tracking_number: str | None) -> None:
        """Cancel the label at the carrier (ADR 0006).

        The default raises :class:`CancelNotSupported`: a channel without an online
        cancellation API must be cancelled manually in its back office. Returning
        normally means the carrier accepted the cancellation.
        """
        raise CancelNotSupported(self.code, "online cancellation is not supported")

    @abstractmethod
    def track(self, tracking_number: str) -> list[TrackingEvent]:
        """Tracking events, oldest first."""

    @abstractmethod
    def find_pickup_points(
        self, postcode: str, country: str = "FR", limit: int = 10
    ) -> list[PickupPoint]:
        """Pickup points near a postcode."""


# --- shared HTTP error translation --------------------------------------------------------


def _retry_after_seconds(response: httpx.Response) -> float | None:
    value = response.headers.get("Retry-After")
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None  # HTTP-date form: let the retry policy use its own back-off


def classify_http_status(carrier: str, response: httpx.Response, message: str) -> CarrierError:
    """Map a non-success HTTP status to an error class (only call when status != 2xx)."""
    status = response.status_code
    if status == 429:
        return RateLimitedError(carrier, message, _retry_after_seconds(response), str(status))
    if status >= 500:
        return RetryableError(carrier, message, str(status))
    return PermanentError(carrier, message, str(status))


def send(
    carrier: str,
    client: httpx.Client,
    request: httpx.Request,
    *,
    creates_label: bool,
) -> httpx.Response:
    """Send a request, translating transport failures.

    Connection problems never reached the carrier -> RetryableError.
    A timeout after the request was sent is RetryableError for read-only calls and
    UnknownOutcomeError for label creation (the carrier may have created it).
    """
    try:
        return client.send(request)
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
        raise RetryableError(carrier, f"connection failed: {exc.__class__.__name__}") from exc
    except httpx.TimeoutException as exc:
        if creates_label:
            raise UnknownOutcomeError(carrier, "timed out after sending create-label") from exc
        raise RetryableError(carrier, f"timeout: {exc.__class__.__name__}") from exc
    except httpx.TransportError as exc:
        if creates_label:
            raise UnknownOutcomeError(carrier, f"transport error: {exc!r}") from exc
        raise RetryableError(carrier, f"transport error: {exc!r}") from exc
