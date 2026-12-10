"""Shipping provider adapters.

Only the `manual` provider is active: the seller books the courier themselves and enters the
carrier and tracking number, and updates delivery status. Aggregators such as Shiprocket or
Delhivery plug in here by implementing `ShippingProvider` once their API credentials exist;
nothing is simulated.
"""

from dataclasses import dataclass
from typing import Protocol


@dataclass
class ShipmentRequest:
    carrier: str
    tracking_number: str
    tracking_url: str | None
    weight_grams: int | None


@dataclass
class ShipmentBooking:
    carrier: str
    tracking_number: str
    tracking_url: str | None


class ShippingProvider(Protocol):
    code: str
    label: str
    seller_updates_status: bool

    async def book(self, req: ShipmentRequest) -> ShipmentBooking: ...


KNOWN_CARRIERS = {
    "India Post": "https://www.indiapost.gov.in/_layouts/15/dop.portal.tracking/trackconsignment.aspx",
    "Delhivery": "https://www.delhivery.com/track/package/{n}",
    "Blue Dart": "https://www.bluedart.com/tracking",
    "DTDC": "https://www.dtdc.in/tracking.asp",
    "Ekart": "https://ekartlogistics.com/track/{n}",
    "Xpressbees": "https://www.xpressbees.com/shipment/tracking?awbNo={n}",
    "Shadowfax": "https://tracker.shadowfax.in/#/track/{n}",
}


class ManualProvider:
    code = "manual"
    label = "Self-ship (enter tracking)"
    seller_updates_status = True

    async def book(self, req: ShipmentRequest) -> ShipmentBooking:
        url = req.tracking_url
        if not url and req.carrier in KNOWN_CARRIERS:
            url = KNOWN_CARRIERS[req.carrier].replace("{n}", req.tracking_number)
        return ShipmentBooking(req.carrier, req.tracking_number, url)


PROVIDERS: dict[str, ShippingProvider] = {"manual": ManualProvider()}


def get_provider(code: str) -> ShippingProvider:
    return PROVIDERS[code]
