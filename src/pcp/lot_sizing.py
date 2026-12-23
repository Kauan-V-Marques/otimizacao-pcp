"""Lot-sizing rules applied to a vector of net requirements.

Every function receives ``net`` (net requirement per period, index 0 = first
period) and returns ``receipts`` of the same length such that the cumulative
receipts never fall behind the cumulative net requirements::

    sum(receipts[:t+1]) >= sum(net[:t+1])   for every t

Rules
-----
* ``lot_for_lot`` - order exactly the net requirement of each period
  (optionally rounded up to a minimum lot / multiple).
* ``fixed_order_quantity`` - order in multiples of a fixed lot ``q``
  (e.g. the EOQ) whenever the carried stock does not cover the period.
* ``wagner_whitin`` - dynamic programming that minimises setup + holding cost
  exactly (Wagner & Whitin, 1958).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass


def _round_up(q: float, min_lot: float = 0.0, multiple: float = 0.0) -> float:
    q = max(q, min_lot)
    if multiple > 0:
        q = math.ceil(q / multiple - 1e-9) * multiple
    return q


def lot_for_lot(net: Sequence[float], min_lot: float = 0.0, multiple: float = 0.0) -> list[float]:
    """Order the net requirement of each period (rounded to lot constraints).

    If rounding creates leftovers, they are used before ordering again.
    """
    receipts = []
    carry = 0.0
    for n in net:
        need = n - carry
        if need > 1e-9:
            q = _round_up(need, min_lot, multiple)
            receipts.append(q)
            carry += q - n
        else:
            receipts.append(0.0)
            carry -= n
    return receipts


def eoq(demand_per_period: float, setup_cost: float, holding_cost: float) -> float:
    """Economic order quantity: ``sqrt(2 * D * S / H)``.

    ``D`` and ``H`` must use the same time unit (e.g. per week).
    """
    if demand_per_period <= 0:
        return 0.0
    if setup_cost <= 0 or holding_cost <= 0:
        raise ValueError("setup and holding costs must be positive")
    return math.sqrt(2 * demand_per_period * setup_cost / holding_cost)


def fixed_order_quantity(net: Sequence[float], q: float, multiple: float = 0.0) -> list[float]:
    """Order ``k * q`` (smallest ``k``) whenever carried stock is insufficient."""
    if q <= 0:
        return lot_for_lot(net, multiple=multiple)
    q = _round_up(q, 0.0, multiple)
    receipts = []
    carry = 0.0
    for n in net:
        if n - carry > 1e-9:
            k = math.ceil((n - carry) / q - 1e-9)
            receipts.append(k * q)
            carry += k * q - n
        else:
            receipts.append(0.0)
            carry -= n
    return receipts


@dataclass
class WWResult:
    receipts: list[float]
    cost: float
    order_periods: list[int]


def wagner_whitin(net: Sequence[float], setup_cost: float, holding_cost: float) -> WWResult:
    """Exact uncapacitated lot sizing by dynamic programming, O(T^2).

    ``F[j]`` = minimum cost to cover periods ``0..j-1``. Ordering in period
    ``i`` to cover ``i..j-1`` costs ``S + H * sum_{t=i}^{j-1} (t - i) * d_t``
    (stock is held at the end of each period it is carried through).
    Periods with zero requirement never trigger an order on their own.
    """
    T = len(net)
    F = [0.0] + [math.inf] * T
    choice = [0] * (T + 1)
    for j in range(1, T + 1):
        for i in range(j):
            if net[i] <= 1e-12 and any(net[k] > 1e-12 for k in range(i, j)):
                continue  # ordering in an empty period is never better
            if all(net[k] <= 1e-12 for k in range(i, j)):
                cost = F[i]
            else:
                holding = sum((t - i) * net[t] for t in range(i, j))
                cost = F[i] + setup_cost + holding_cost * holding
            if cost < F[j] - 1e-12:
                F[j] = cost
                choice[j] = i
    receipts = [0.0] * T
    orders = []
    j = T
    while j > 0:
        i = choice[j]
        qty = sum(net[i:j])
        if qty > 1e-12:
            receipts[i] = qty
            orders.append(i)
        j = i
    return WWResult(receipts, F[T], sorted(orders))


def total_cost(net: Sequence[float], receipts: Sequence[float], setup_cost: float, holding_cost: float) -> float:
    """Setup + end-of-period holding cost of a receipts plan (validates coverage)."""
    stock = 0.0
    cost = 0.0
    for n, r in zip(net, receipts, strict=True):
        if r > 1e-12:
            cost += setup_cost
        stock += r - n
        if stock < -1e-9:
            raise ValueError("plan does not cover the requirements")
        cost += holding_cost * stock
    return cost
