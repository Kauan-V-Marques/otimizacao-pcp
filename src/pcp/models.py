"""Domain objects for the planning scenario."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class LotRule:
    rule: str = "L4L"  # L4L | FOQ | EOQ | WW
    quantity: float = 0.0  # for FOQ (or an explicit EOQ)
    min_lot: float = 0.0
    multiple: float = 0.0
    setup_cost: float = 0.0  # per order
    holding_cost: float = 0.0  # per unit per period


@dataclass
class Item:
    code: str
    description: str = ""
    lead_time: int = 0  # periods
    on_hand: float = 0.0
    safety_stock: float = 0.0
    lot: LotRule = field(default_factory=LotRule)
    scheduled_receipts: dict[int, float] = field(default_factory=dict)  # period (1-based) -> qty


@dataclass
class BomLine:
    parent: str
    child: str
    quantity: float
    scrap: float = 0.0  # fraction, 0.05 = 5%

    @property
    def gross_quantity(self) -> float:
        return self.quantity * (1 + self.scrap)


@dataclass
class RoutingStep:
    item: str
    work_center: str
    setup_hours: float
    run_hours_per_unit: float


@dataclass
class WorkCenter:
    code: str
    hours_per_period: float
    overrides: dict[int, float] = field(default_factory=dict)  # period -> hours

    def capacity(self, period: int) -> float:
        return self.overrides.get(period, self.hours_per_period)


@dataclass
class Scenario:
    periods: int
    items: dict[str, Item]
    bom: list[BomLine]
    demand: dict[str, dict[int, float]]  # item -> {period: qty}
    routings: list[RoutingStep] = field(default_factory=list)
    work_centers: dict[str, WorkCenter] = field(default_factory=dict)
    period_label: str = "week"
