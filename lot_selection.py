"""Local fixture for the Holiday Rush next-expiring lot rule."""

from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from typing import Iterable, Mapping


@dataclass(frozen=True)
class Lot:
    sku: str
    lot_id: str
    expires_on: date | datetime
    available_units: int | Decimal


def lots_from_inventory_rows(rows: Iterable[Mapping[str, str]], warehouse_id: str) -> Iterable[Lot]:
    """Read one warehouse's lot timestamps and quantities from the SCO contest snapshot."""
    for row in rows:
        if row["LocationId"] != warehouse_id:
            continue
        quantity = Decimal(row["Quantity"])
        if not quantity.is_finite():
            raise ValueError(f"Invalid quantity on inventory lot {row['id']}")
        yield Lot(row["ProductId"], row["id"], datetime.fromisoformat(row["ExpirationDate"]), quantity)


def next_shippable_lot(lots: Iterable[Lot], sku: str, as_of: date) -> Lot | None:
    """Choose the earliest in-stock expiration after the calendar-day shipping window."""
    def eligible_lots():
        for lot in lots:
            if lot.sku != sku or lot.available_units <= 0:
                continue
            expiry = lot.expires_on
            expiry_date, expiry_time = (expiry.date(), expiry.time()) if isinstance(expiry, datetime) else (expiry, time.min)
            if (expiry_date - as_of).days > 21:
                yield (expiry_date, expiry_time, lot.lot_id), lot

    selected = min(eligible_lots(), key=lambda candidate: candidate[0], default=None)
    return selected[1] if selected else None
