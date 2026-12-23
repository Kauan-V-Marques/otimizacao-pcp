"""Command line interface: ``pcp --help``."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import typer

from . import lot_sizing as ls
from .gantt import gantt_html, gantt_png
from .io import load_problem, load_scenario
from .mrp import planned_orders, run_mrp
from .rccp import capacity_load, overloads, utilization_matrix
from .scheduling import solve

app = typer.Typer(help="Production planning: MRP, RCCP and job-shop scheduling.", no_args_is_help=True)

pd.set_option("display.width", 160)
pd.set_option("display.max_columns", 30)


def _fmt(df: pd.DataFrame) -> str:
    return df.to_string(float_format=lambda x: f"{x:g}")


@app.command()
def mrp(
    cenario: Path = typer.Argument(..., exists=True, help="scenario YAML file or CSV folder"),
    out: Path | None = typer.Option(None, help="folder for planned_orders.csv and mrp_records.csv"),
    item: list[str] | None = typer.Option(None, help="only print these items"),
) -> None:
    """Run the MRP explosion and print the time-phased records."""
    sc = load_scenario(cenario)
    plans = run_mrp(sc)
    records = []
    for code, plan in sorted(plans.items(), key=lambda kv: (kv[1].level, kv[0])):
        frame = plan.to_frame()
        if not item or code in item:
            lt = sc.items[code].lead_time
            typer.echo(f"\n== {code} (level {plan.level}, LT {lt}, lot {sc.items[code].lot.rule}) ==")
            typer.echo(_fmt(frame))
            for msg in plan.messages:
                typer.echo(f"  ! {msg}")
        long = frame.reset_index(names="row").melt(id_vars="row", var_name="period", value_name="quantity")
        long.insert(0, "item", code)
        records.append(long)
    orders = planned_orders(plans, sc)
    typer.echo("\nPlanned orders:")
    typer.echo(_fmt(orders.sort_values(["release_period", "level", "item"])) if len(orders) else "  none")
    if out:
        out.mkdir(parents=True, exist_ok=True)
        orders.to_csv(out / "planned_orders.csv", index=False)
        pd.concat(records).to_csv(out / "mrp_records.csv", index=False)
        typer.echo(f"\nwritten: {out / 'planned_orders.csv'}, {out / 'mrp_records.csv'}")


@app.command()
def rccp(
    cenario: Path = typer.Argument(..., exists=True),
    out: Path | None = typer.Option(None, help="folder for rccp.csv"),
) -> None:
    """Rough-cut capacity check of the MRP planned orders."""
    sc = load_scenario(cenario)
    load = capacity_load(run_mrp(sc), sc)
    typer.echo("Utilization by work center and period (1.0 = 100%):")
    typer.echo(_fmt(utilization_matrix(load)))
    over = overloads(load)
    if len(over):
        typer.echo("\nOverloads:")
        typer.echo(_fmt(over))
    else:
        typer.echo("\nNo overloads.")
    if out:
        out.mkdir(parents=True, exist_ok=True)
        load.to_csv(out / "rccp.csv", index=False)
        typer.echo(f"\nwritten: {out / 'rccp.csv'}")


@app.command()
def schedule(
    problema: Path = typer.Argument(..., exists=True, help="jobs YAML or CSV"),
    objective: str = typer.Option("makespan", help="makespan | tardiness | lex"),
    time_limit: float = typer.Option(10.0, help="solver time limit (s)"),
    out: Path | None = typer.Option(None, help="folder for schedule.csv, gantt.png and gantt.html"),
) -> None:
    """Solve the job shop with CP-SAT and export the Gantt chart."""
    jobs, downs, unit = load_problem(problema)
    res = solve(jobs, downs, objective=objective, time_limit=time_limit)
    typer.echo(
        f"status: {res.status} | makespan: {res.makespan} {unit} | weighted tardiness: {res.weighted_tardiness:g}"
    )
    typer.echo(_fmt(res.job_summary(jobs)))
    if out:
        out.mkdir(parents=True, exist_ok=True)
        res.tasks.to_csv(out / "schedule.csv", index=False)
        png = gantt_png(res, out / "gantt.png", unit)
        html = gantt_html(res, out / "gantt.html", unit)
        typer.echo(f"written: {out / 'schedule.csv'}, {png}, {html}")


@app.command("lot-sizing")
def lot_sizing_cmd(
    demand: str = typer.Option(..., help="comma-separated net requirements, e.g. 20,50,10,50"),
    setup: float = typer.Option(..., help="setup/order cost"),
    holding: float = typer.Option(..., help="holding cost per unit per period"),
) -> None:
    """Compare lot-for-lot, EOQ and Wagner-Whitin on a requirement vector."""
    net = [float(x) for x in demand.split(",")]
    q = ls.eoq(sum(net) / len(net), setup, holding)
    plans = {
        "L4L": ls.lot_for_lot(net),
        f"EOQ ({q:.1f})": ls.fixed_order_quantity(net, round(q)),
        "Wagner-Whitin": ls.wagner_whitin(net, setup, holding).receipts,
    }
    for name, rec in plans.items():
        cost = ls.total_cost(net, rec, setup, holding)
        typer.echo(f"{name:16} cost={cost:10.2f}  receipts={[round(r, 2) for r in rec]}")


if __name__ == "__main__":  # pragma: no cover
    app()
