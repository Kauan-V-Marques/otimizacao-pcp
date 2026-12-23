"""Input loading, Gantt export and CLI end-to-end tests on the synthetic example."""

from pathlib import Path

import pandas as pd
from typer.testing import CliRunner

from pcp.cli import app
from pcp.gantt import gantt_html, gantt_png
from pcp.io import load_problem, load_scenario, shift_downtimes
from pcp.mrp import run_mrp
from pcp.scheduling import solve

EX = Path(__file__).resolve().parents[1] / "examples" / "metalurgica"
runner = CliRunner()


def test_load_yaml_scenario():
    sc = load_scenario(EX / "cenario.yaml")
    assert sc.periods == 8
    assert sc.items["BRA-220"].lot.rule == "WW"
    assert sc.items["CHP-920"].scheduled_receipts == {2: 100.0}
    assert sc.work_centers["CORTE"].capacity(4) == 32
    plans = run_mrp(sc)
    assert plans["BAR-910"].level == 2


def test_csv_folder_matches_yaml_for_shared_items():
    csv = run_mrp(load_scenario(EX / "csv"))
    yml = load_scenario(EX / "cenario.yaml")
    assert set(csv) == {"SUP-200", "BRA-220", "BASE-210", "BAR-910", "CHP-920"}
    assert load_scenario(EX / "csv").items["BRA-220"].lot.setup_cost == yml.items["BRA-220"].lot.setup_cost
    assert csv["SUP-200"].gross[:3] == [0, 40, 30]  # demand.csv: period 2 = 40, period 3 = 30


def test_shift_downtimes():
    d = shift_downtimes("M", 24, 6, 22, 2)
    assert [(x.start, x.end) for x in d] == [(0, 6), (22, 30), (46, 48)]
    assert shift_downtimes("M", 8, 0, 8, 3) == []


def test_load_problem_yaml_and_csv():
    jobs, downs, unit = load_problem(EX / "ordens.yaml")
    assert len(jobs) == 8 and unit == "h"
    assert any(d.reason == "off shift" for d in downs)
    jobs, downs, _ = load_problem(EX / "csv" / "ordens.csv")
    assert [j.id for j in jobs] == ["OP-A", "OP-B", "OP-C"]
    assert jobs[2].release == 1 and downs[0].machine == "SOLDA"


def test_gantt_outputs(tmp_path):
    jobs, downs, unit = load_problem(EX / "csv" / "ordens.csv")
    res = solve(jobs, downs, objective="lex")
    png = gantt_png(res, tmp_path / "g.png", unit)
    html = gantt_html(res, tmp_path / "g.html", unit)
    assert png.read_bytes()[:4] == b"\x89PNG"
    text = html.read_text(encoding="utf-8")
    assert "plotly" in text.lower() and "OP-B" in text


def test_cli_mrp_writes_files(tmp_path):
    r = runner.invoke(app, ["mrp", str(EX / "cenario.yaml"), "--out", str(tmp_path), "--item", "BRA-220"])
    assert r.exit_code == 0, r.output
    assert "BRA-220" in r.output and "Planned orders" in r.output
    orders = pd.read_csv(tmp_path / "planned_orders.csv")
    assert {"item", "release_period", "quantity"} <= set(orders.columns)
    assert (tmp_path / "mrp_records.csv").exists()


def test_cli_rccp_reports_overload(tmp_path):
    r = runner.invoke(app, ["rccp", str(EX / "cenario.yaml"), "--out", str(tmp_path)])
    assert r.exit_code == 0, r.output
    assert "Overloads" in r.output and "SOLDA" in r.output
    assert (tmp_path / "rccp.csv").exists()


def test_cli_schedule(tmp_path):
    r = runner.invoke(app, ["schedule", str(EX / "ordens.yaml"), "--objective", "lex", "--out", str(tmp_path)])
    assert r.exit_code == 0, r.output
    assert "status: OPTIMAL" in r.output
    for f in ("schedule.csv", "gantt.png", "gantt.html"):
        assert (tmp_path / f).exists()


def test_cli_lot_sizing():
    r = runner.invoke(
        app, ["lot-sizing", "--demand", "20,50,10,50,50,10,20,40,20,30", "--setup", "100", "--holding", "1"]
    )
    assert r.exit_code == 0
    assert "cost=    580.00" in r.output
