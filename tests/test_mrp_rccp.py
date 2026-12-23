"""MRP explosion and RCCP tests on small hand-solved structures."""

import pytest

from pcp.models import BomLine, Item, LotRule, RoutingStep, Scenario, WorkCenter
from pcp.mrp import low_level_codes, planned_orders, run_mrp
from pcp.rccp import capacity_load, overloads, utilization_matrix


def two_level(**b_kwargs):
    items = {
        "A": Item("A", lead_time=1, on_hand=10),
        "B": Item("B", lead_time=1, on_hand=15, **b_kwargs),
    }
    return Scenario(periods=4, items=items, bom=[BomLine("A", "B", 2)], demand={"A": {3: 30, 4: 20}})


def test_two_level_explosion_hand_checked():
    # A: gross [0,0,30,20], OH 10 -> net [0,0,20,20], receipts L4L [0,0,20,20]
    #    releases (LT 1) [0,20,20,0]
    # B: gross = 2 x A releases = [0,40,40,0], OH 15
    #    p2: 15 - 40 -> net 25 ; p3: net 40 -> releases (LT 1) [25,40,0,0]
    plans = run_mrp(two_level())
    a, b = plans["A"], plans["B"]
    assert a.net == [0, 0, 20, 20]
    assert a.planned_releases == [0, 20, 20, 0]
    assert a.projected_on_hand == [10, 10, 0, 0]
    assert b.gross == [0, 40, 40, 0]
    assert b.net == [0, 25, 40, 0]
    assert b.planned_releases == [25, 40, 0, 0]
    assert b.past_due == 0


def test_safety_stock_raises_net_requirement():
    # B keeps 5 units: p2 net = 40 + 5 - 15 = 30, p3 net = 40
    b = run_mrp(two_level(safety_stock=5))["B"]
    assert b.net == [0, 30, 40, 0]
    assert min(b.projected_on_hand[1:]) == 5


def test_scheduled_receipt_is_netted():
    b = run_mrp(two_level(scheduled_receipts={2: 25}))["B"]
    assert b.net == [0, 0, 40, 0]


def test_scrap_inflates_component_demand():
    sc = two_level()
    sc.bom = [BomLine("A", "B", 2, scrap=0.10)]
    b = run_mrp(sc)["B"]
    assert b.gross == pytest.approx([0, 44, 44, 0])  # 20 * 2 * 1.10


def test_past_due_is_flagged_and_still_exploded():
    sc = two_level()
    sc.items["B"].lead_time = 2
    sc.items["C"] = Item("C", lead_time=0)
    sc.bom.append(BomLine("B", "C", 1))
    plans = run_mrp(sc)
    b = plans["B"]
    # receipt of 25 needed in p2 with LT 2 -> should have been released in p0
    assert b.past_due == 25
    assert b.planned_releases == [40, 0, 0, 0]
    assert any("expedited" in m for m in b.messages)
    assert plans["C"].gross[0] == 65  # 25 past due + 40 regular, both exploded in p1
    orders = planned_orders(plans, sc)
    assert orders[orders.expedite].quantity.tolist() == [25]


def test_low_level_code_uses_deepest_level():
    # C is used by A directly (level 1) and by B (level 2) -> LLC(C) = 2
    items = {c: Item(c) for c in "ABC"}
    bom = [BomLine("A", "B", 1), BomLine("A", "C", 1), BomLine("B", "C", 1)]
    assert low_level_codes(items, bom) == {"A": 0, "B": 1, "C": 2}


def test_common_component_aggregates_demand():
    items = {c: Item(c) for c in "ABC"}
    bom = [BomLine("A", "C", 1), BomLine("B", "C", 3)]
    sc = Scenario(periods=2, items=items, bom=bom, demand={"A": {2: 4}, "B": {2: 2}})
    assert run_mrp(sc)["C"].gross == [0, 4 + 6]


def test_cycle_detected():
    items = {c: Item(c) for c in "ABC"}
    with pytest.raises(ValueError, match="cycle"):
        low_level_codes(items, [BomLine("A", "B", 1), BomLine("B", "C", 1), BomLine("C", "B", 1)])
    with pytest.raises(ValueError):
        low_level_codes(items, [BomLine("A", "X", 1)])


def test_lot_rules_in_mrp():
    sc = two_level()
    sc.items["B"].lot = LotRule(rule="FOQ", quantity=50)
    assert run_mrp(sc)["B"].planned_receipts == [0, 50, 50, 0]
    sc.items["B"].lot = LotRule(rule="WW", setup_cost=1000, holding_cost=0.1)
    assert run_mrp(sc)["B"].planned_receipts == [0, 65, 0, 0]
    sc.items["B"].lot = LotRule(rule="EOQ", setup_cost=10, holding_cost=1)  # avg gross 20 -> sqrt(400) = 20
    assert run_mrp(sc)["B"].planned_receipts == [0, 40, 40, 0]
    sc.items["B"].lot = LotRule(rule="XYZ")
    with pytest.raises(ValueError):
        run_mrp(sc)


def test_record_frame_shape():
    frame = run_mrp(two_level())["A"].to_frame()
    assert list(frame.columns) == [1, 2, 3, 4]
    assert "Planned order releases" in frame.index


def test_rccp_hand_checked():
    # A releases [0,20,20,0]; routing on W: 2 h setup + 0.5 h/unit -> p2 = p3 = 12 h
    # B releases [25,40,0,0]; routing on W: 1 h setup + 0.2 h/unit -> p1 = 6 h, p2 = 9 h
    sc = two_level()
    sc.work_centers = {"W": WorkCenter("W", 15, overrides={2: 10})}
    sc.routings = [RoutingStep("A", "W", 2, 0.5), RoutingStep("B", "W", 1, 0.2)]
    load = capacity_load(run_mrp(sc), sc)
    assert load.load_h.tolist() == [6, 21, 12, 0]
    assert load.capacity_h.tolist() == [15, 10, 15, 15]
    over = overloads(load)
    assert over.period.tolist() == [2] and over.overload_h.tolist() == [11]
    assert utilization_matrix(load).loc["W", 2] == pytest.approx(2.1)


def test_rccp_unknown_work_center():
    sc = two_level()
    sc.routings = [RoutingStep("A", "NOPE", 1, 1)]
    with pytest.raises(ValueError):
        capacity_load(run_mrp(sc), sc)
