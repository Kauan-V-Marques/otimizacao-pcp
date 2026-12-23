"""Lot-sizing tests: hand-checked cases and brute-force optimality checks."""

import itertools
import math
import random

import pytest

from pcp.lot_sizing import eoq, fixed_order_quantity, lot_for_lot, total_cost, wagner_whitin


def brute_force_cost(net, setup, holding):
    """Try every set of order periods (an order covers until the next one)."""
    T = len(net)
    best = math.inf
    first = next(i for i, n in enumerate(net) if n > 0)
    for mask in itertools.product([0, 1], repeat=T - first - 1):
        orders = [first] + [first + 1 + i for i, b in enumerate(mask) if b]
        receipts = [0.0] * T
        for k, o in enumerate(orders):
            end = orders[k + 1] if k + 1 < len(orders) else T
            receipts[o] = sum(net[o:end])
        best = min(best, total_cost(net, receipts, setup, holding))
    return best


def test_eoq_formula():
    # sqrt(2 * 1000 * 50 / 4) = sqrt(25000) = 158.113883...
    assert eoq(1000, 50, 4) == pytest.approx(158.113883, abs=1e-6)
    assert eoq(0, 50, 4) == 0.0
    with pytest.raises(ValueError):
        eoq(10, 0, 1)


def test_lot_for_lot_plain_and_multiple():
    assert lot_for_lot([5, 0, 7]) == [5, 0, 7]
    # multiple 20: p1 needs 10 -> 20 (carry 10); p3 needs 25 - 10 = 15 -> 20
    assert lot_for_lot([10, 0, 25], multiple=20) == [20, 0, 20]
    # minimum lot 30 on a need of 12 -> 30, leftover covers the next 12 + 6
    assert lot_for_lot([12, 12, 6, 1], min_lot=30) == [30, 0, 0, 30]


def test_fixed_order_quantity():
    # q = 30: p1 30 (carry 20), p2 carry 10, p3 carry 0, p4 needs 50 -> 2 x 30
    assert fixed_order_quantity([10, 10, 10, 50], 30) == [30, 0, 0, 60]
    assert fixed_order_quantity([4, 4], 0) == [4, 4]  # q = 0 falls back to L4L


def test_wagner_whitin_two_periods_hand_checked():
    # d = [10, 10], H = 1:
    #  one order : S + 1 * 10 (10 units carried one period)
    #  two orders: 2S
    # S = 15 -> one order (25 < 30); S = 5 -> two orders (10 < 15)
    r = wagner_whitin([10, 10], 15, 1)
    assert r.receipts == [20, 0] and r.cost == 25
    r = wagner_whitin([10, 10], 5, 1)
    assert r.receipts == [10, 10] and r.cost == 10


def test_wagner_whitin_textbook_instance():
    # Classic 10-period instance, S = 100, H = 1 per unit-period.
    net = [20, 50, 10, 50, 50, 10, 20, 40, 20, 30]
    r = wagner_whitin(net, 100, 1)
    # orders in periods 1, 4, 8 -> 80, 130, 90
    #   holding = (50*1 + 10*2) + (50*1 + 10*2 + 20*3) + (20*1 + 30*2) = 70 + 130 + 80 = 280
    #   setups  = 3 * 100 = 300  -> total 580
    assert r.order_periods == [0, 3, 7]
    assert r.receipts == [80, 0, 0, 130, 0, 0, 0, 90, 0, 0]
    assert r.cost == pytest.approx(580)
    assert r.cost == pytest.approx(brute_force_cost(net, 100, 1))
    # It must beat (or tie) the heuristics
    assert r.cost <= total_cost(net, lot_for_lot(net), 100, 1)
    assert r.cost <= total_cost(net, fixed_order_quantity(net, round(eoq(30, 100, 1))), 100, 1)


@pytest.mark.parametrize("seed", range(8))
def test_wagner_whitin_matches_brute_force(seed):
    rng = random.Random(seed)
    net = [rng.choice([0, 0, 5, 10, 20, 40, 80]) for _ in range(rng.randint(3, 9))]
    net[rng.randrange(len(net))] = 15  # at least one positive requirement
    setup, holding = rng.choice([20, 60, 150]), rng.choice([0.5, 1, 2])
    r = wagner_whitin(net, setup, holding)
    assert r.cost == pytest.approx(brute_force_cost(net, setup, holding))
    assert r.cost == pytest.approx(total_cost(net, r.receipts, setup, holding))


def test_wagner_whitin_zero_periods():
    r = wagner_whitin([0, 0, 10, 0, 10], 50, 1)
    assert r.receipts[0] == 0 and r.receipts[1] == 0  # never order before the first need
    assert sum(r.receipts) == 20
    assert wagner_whitin([0, 0], 50, 1).cost == 0


def test_total_cost_rejects_shortage():
    with pytest.raises(ValueError):
        total_cost([10, 10], [10, 0], 5, 1)
