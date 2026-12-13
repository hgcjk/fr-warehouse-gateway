"""Base for channels that exist only as an interface in v1 (needs a carrier contract)."""

from app.carriers.base import CarrierAdapter, Label, LabelRequest, PickupPoint, TrackingEvent
from app.carriers.errors import CarrierDisabledError


class StubAdapter(CarrierAdapter):
    label_enabled = False

    def create_label(self, request: LabelRequest) -> Label:
        raise CarrierDisabledError(self.code)

    def find_label(self, reference: str) -> Label | None:
        raise CarrierDisabledError(self.code)

    def track(self, tracking_number: str) -> list[TrackingEvent]:
        raise CarrierDisabledError(self.code)

    def find_pickup_points(
        self, postcode: str, country: str = "FR", limit: int = 10
    ) -> list[PickupPoint]:
        raise CarrierDisabledError(self.code)
