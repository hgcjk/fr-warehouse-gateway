"""Render a 100 x 150 mm shipping label with reportlab.

Only the built-in Helvetica fonts are used, so every string is reduced to
Latin-1 first (unsupported characters become ``?``). The barcode is Code128 with
the tracking number.
"""

from __future__ import annotations

import io
from collections.abc import Iterable

from reportlab.graphics.barcode.code128 import Code128
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen import canvas

from app.carriers.base import Address
from app.models.order import Order
from app.models.shipment import Shipment
from app.rating.service import today

PAGE_WIDTH = 100 * mm
PAGE_HEIGHT = 150 * mm
MARGIN = 10 * mm
CONTENT_WIDTH = PAGE_WIDTH - 2 * MARGIN


def _latin1(value: object) -> str:
    """Reportlab's standard fonts only encode Latin-1; replace the rest with ``?``."""
    text = "" if value is None else str(value)
    return text.encode("latin-1", "replace").decode("latin-1")


def _fit(text: object, font: str, size: float, max_width: float) -> str:
    """Latin-1 text, shortened with an ellipsis when it would overflow the page."""
    value = _latin1(text)
    if pdfmetrics.stringWidth(value, font, size) <= max_width:
        return value
    ellipsis = "..."
    while value and pdfmetrics.stringWidth(value + ellipsis, font, size) > max_width:
        value = value[:-1]
    return value + ellipsis


def _draw(
    surface: canvas.Canvas,
    x: float,
    y: float,
    text: object,
    *,
    font: str = "Helvetica",
    size: float = 9,
    max_width: float = CONTENT_WIDTH,
) -> None:
    surface.setFont(font, size)
    surface.drawString(x, y, _fit(text, font, size, max_width))


def _weight(value: object) -> str:
    text = f"{value:.3f}".rstrip("0").rstrip(".")
    return f"{text} kg"


def render_label(*, shipment: Shipment, order: Order, sender: Address) -> bytes:
    """Render the label PDF for a created shipment; returns the PDF bytes."""
    buffer = io.BytesIO()
    surface = canvas.Canvas(buffer, pagesize=(PAGE_WIDTH, PAGE_HEIGHT))
    surface.setTitle(f"Label {_latin1(shipment.reference)}")
    draw_label_page(surface, shipment=shipment, order=order, sender=sender)
    surface.showPage()
    surface.save()
    return buffer.getvalue()


def render_labels(labels: Iterable[tuple[Shipment, Order]], *, sender: Address) -> bytes:
    """Render one 100 x 150 mm page per item, in the given order, into one PDF.

    Every page is drawn on a single canvas, so no PDF merging library is needed:
    reportlab emits one page per ``showPage`` call.
    """
    buffer = io.BytesIO()
    surface = canvas.Canvas(buffer, pagesize=(PAGE_WIDTH, PAGE_HEIGHT))
    surface.setTitle("Labels")
    page_count = 0
    for shipment, order in labels:
        draw_label_page(surface, shipment=shipment, order=order, sender=sender)
        surface.showPage()
        page_count += 1
    if page_count == 0:
        raise ValueError("at least one label is required to render a PDF")
    surface.save()
    return buffer.getvalue()


def draw_label_page(
    surface: canvas.Canvas, *, shipment: Shipment, order: Order, sender: Address
) -> None:
    """Draw one label on the current page of the given canvas (the caller paginates)."""
    # Demonstration watermark, drawn first so the shipping data stays readable.
    surface.saveState()
    surface.setFillColorRGB(0.86, 0.86, 0.86)
    surface.setFont("Helvetica-Bold", 40)
    surface.translate(PAGE_WIDTH / 2, PAGE_HEIGHT / 2)
    surface.rotate(45)
    surface.drawCentredString(0, 0, "DÉMONSTRATION")
    surface.restoreState()

    surface.setFillColorRGB(0.08, 0.08, 0.08)
    surface.setStrokeColorRGB(0.25, 0.25, 0.25)

    # Header: channel code and service code.
    _draw(
        surface,
        MARGIN,
        PAGE_HEIGHT - 30,
        shipment.carrier.upper(),
        font="Helvetica-Bold",
        size=22,
    )
    _draw(
        surface,
        MARGIN,
        PAGE_HEIGHT - 49,
        shipment.service,
        font="Helvetica-Bold",
        size=13,
    )
    surface.setLineWidth(1)
    surface.line(MARGIN, PAGE_HEIGHT - 59, PAGE_WIDTH - MARGIN, PAGE_HEIGHT - 59)

    # Tracking number and Code128 barcode.
    tracking = _latin1(shipment.tracking_number or shipment.reference)
    _draw(surface, MARGIN, PAGE_HEIGHT - 80, "TRACKING NUMBER", size=8)
    _draw(
        surface,
        MARGIN,
        PAGE_HEIGHT - 103,
        tracking,
        font="Helvetica-Bold",
        size=16,
    )

    barcode_value = tracking.encode("ascii", "replace").decode("ascii") or "DEMO"
    barcode = Code128(barcode_value, barHeight=44)
    if barcode.width > CONTENT_WIDTH:
        bar_width = max(0.15, barcode.barWidth * CONTENT_WIDTH / barcode.width)
        barcode = Code128(barcode_value, barHeight=44, barWidth=bar_width)
    barcode.drawOn(
        surface,
        MARGIN + (CONTENT_WIDTH - barcode.width) / 2,
        PAGE_HEIGHT - 190,
    )

    # Recipient block: postcode + city in bold.
    _draw(surface, MARGIN, PAGE_HEIGHT - 212, "DESTINATAIRE", size=7)
    _draw(
        surface,
        MARGIN,
        PAGE_HEIGHT - 228,
        order.recipient_name,
        font="Helvetica-Bold",
        size=11,
    )
    _draw(surface, MARGIN, PAGE_HEIGHT - 243, order.address_line, size=10)
    _draw(
        surface,
        MARGIN,
        PAGE_HEIGHT - 258,
        f"{order.postcode} {order.city}",
        font="Helvetica-Bold",
        size=11,
    )

    # Sender block, small print.
    _draw(surface, MARGIN, PAGE_HEIGHT - 280, "EXPÉDITEUR", size=7)
    sender_lines = [
        sender.company or sender.name,
        sender.name if sender.company and sender.company != sender.name else None,
        sender.line1,
        f"{sender.postcode} {sender.city}",
        sender.phone,
    ]
    y = PAGE_HEIGHT - 292
    for line in sender_lines:
        if line:
            _draw(surface, MARGIN, y, line, size=7.5)
            y -= 10

    # Footer: weight, reference and issue date.
    surface.setLineWidth(0.5)
    surface.line(MARGIN, 78, PAGE_WIDTH - MARGIN, 78)
    _draw(surface, MARGIN, 62, f"POIDS : {_weight(order.weight_kg)}", size=8)
    _draw(surface, MARGIN, 49, f"RÉFÉRENCE : {shipment.reference}", size=8)
    issued = shipment.created_at.date() if shipment.created_at else today()
    _draw(surface, MARGIN, 36, f"DATE : {issued.isoformat()}", size=8)
