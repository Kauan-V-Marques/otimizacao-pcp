# otimizacao-pcp

[![CI](https://github.com/Kauan-V-Marques/otimizacao-pcp/actions/workflows/ci.yml/badge.svg)](https://github.com/Kauan-V-Marques/otimizacao-pcp/actions/workflows/ci.yml)

Production planning and control (PCP) toolkit in Python: **MRP explosion**
over multi-level bills of materials with lead-time offsetting and lot sizing
(lot-for-lot, EOQ / fixed quantity, **Wagner-Whitin**), a **rough-cut
capacity check (RCCP)**, and **job-shop scheduling with Google OR-Tools
CP-SAT** (makespan, weighted tardiness, machine calendars), with Gantt charts
in PNG and interactive HTML. Inputs are YAML or CSV; the bundled example is a
synthetic metalworking shop.

> All items, quantities, costs and orders in `examples/` are fictitious and
> were written for this project.

## Objective / skill demonstrated

It puts **production planning & control (PCP)** experience into code and
connects it to **operations research**:

| Résumé item | Where it shows up |
|---|---|
| PCP / MRP | `mrp.py` – netting, safety stock, scrap, low-level codes, past-due detection |
| Inventory theory | `lot_sizing.py` – EOQ, Wagner-Whitin DP (checked against brute force) |
| Capacity planning | `rccp.py` – load vs. available hours, overload report |
| Optimisation | `scheduling.py` – CP-SAT job shop, downtime windows, lexicographic objective |
| Python / pandas / data viz | pandas records, matplotlib + plotly Gantt |

## Architecture

```mermaid
flowchart LR
    Y[(YAML / CSV<br/>items, BOM, MPS,<br/>work centers, routings)] --> IO[io.py]
    J[(YAML / CSV<br/>jobs, downtimes,<br/>shift calendars)] --> IO
    IO --> MRP[mrp.py<br/>LLC · netting · offset]
    LS[lot_sizing.py<br/>L4L · EOQ · Wagner-Whitin] --> MRP
    MRP --> PO[planned orders]
    PO --> RCCP[rccp.py<br/>load vs capacity]
    IO --> SCH[scheduling.py<br/>OR-Tools CP-SAT]
    SCH --> G[gantt.py<br/>PNG · HTML]
    MRP --> CLI[pcp CLI]
    RCCP --> CLI
    SCH --> CLI
    G --> CLI
    CLI --> OUT[(CSV · PNG · HTML)]
```

## Stack

Python 3.10+ · OR-Tools CP-SAT · pandas · PyYAML · matplotlib · plotly · typer · pytest · ruff · GitHub Actions

## How to run

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

pcp mrp examples/metalurgica/cenario.yaml --out output          # MRP records + planned_orders.csv
pcp rccp examples/metalurgica/cenario.yaml --out output         # utilisation matrix + overloads
pcp schedule examples/metalurgica/ordens.yaml --objective lex --out output   # schedule.csv, gantt.png, gantt.html
pcp lot-sizing --demand 20,50,10,50,50,10,20,40,20,30 --setup 100 --holding 1

# CSV inputs work too
pcp mrp examples/metalurgica/csv
pcp schedule examples/metalurgica/csv/ordens.csv
```

Objectives: `makespan`, `tardiness` (Σ wⱼ·max(0, Cⱼ − dⱼ)) and `lex`
(minimum weighted tardiness first, then the shortest makespan among those
schedules).

## Results / sample output

**MRP record** of the welded arm (common component of both brackets, lot
sizing by Wagner-Whitin with setup R$ 120 and holding R$ 0.40/unit/week):

```text
== BRA-220 (level 1, LT 1, lot WW) ==
period                   1   2   3   4   5   6   7  8
Gross requirements       0 160  60 220  80 180 120  0
Scheduled receipts       0   0   0   0   0   0   0  0
Projected on hand      160  70  10  90  10 130  10 10
Net requirements         0  10  60 220  80 180 120  0
Planned order receipts   0  70   0 300   0 300   0  0
Planned order releases  70   0 300   0 300   0   0  0
```

**RCCP** – the cost-optimal batches above overload welding in weeks 3 and 5,
which is exactly the trade-off a planner has to resolve (split the lot, add
overtime or pull work forward):

```text
Utilization by work center and period (1.0 = 100%):
period           1      2      3      4      5      6      7  8
CORTE       0.1125      0  0.549      0    0.4  0.149      0  0
DOBRA            0      0   0.36      0      0   0.36      0  0
MONTAGEM         0   0.25  0.125 0.3625 0.1625 0.2875 0.2375  0
PINTURA          0 0.3467 0.1533 0.4667 0.1933 0.3867 0.2733  0
SOLDA       0.3875      0 1.5375      0 1.5375      0      0  0

Overloads:
  work_center  period  load_h  capacity_h  utilization  overload_h
0       SOLDA       3    61.5          40       1.5375        21.5
1       SOLDA       5    61.5          40       1.5375        21.5
```

**Scheduling** – 8 shop orders, 5 machines, a 4 h preventive maintenance on
the press brake and a two-shift paint booth (06:00–22:00):

| objective | makespan | weighted tardiness |
|---|---|---|
| makespan | 36 h | 41 |
| tardiness | 37 h | 9 |
| lex (tardiness → makespan) | 37 h | 9 |

All three solve to proven optimality in about a second.

![Gantt chart](docs/gantt_exemplo.png)

**Lot sizing** on the classic 10-period instance (S = 100, H = 1):

```text
L4L              cost=   1000.00
EOQ (77.5)       cost=    779.00
Wagner-Whitin    cost=    580.00  receipts=[80, 0, 0, 130, 0, 0, 0, 90, 0, 0]
```

## Input format

```yaml
# scenario (MRP + RCCP)
periods: 8
items:
  - {code: BRA-220, lead_time: 1, on_hand: 160, safety_stock: 10,
     lot: {rule: WW, setup_cost: 120, holding_cost: 0.40}}   # L4L | FOQ | EOQ | WW
bom:
  - {parent: BRA-220, child: BAR-910, quantity: 0.8, scrap: 0.05}
demand: {SUP-200: {3: 40, 4: 30}}
work_centers: [{code: SOLDA, hours_per_period: 40, overrides: {4: 32}}]
routings: [{item: BRA-220, work_center: SOLDA, setup_hours: 1.5, run_hours_per_unit: 0.2}]
```

```yaml
# scheduling problem
jobs:
  - {id: OP-01, due: 30, weight: 2, release: 0,
     operations: [{machine: CORTE, duration: 4}, {machine: DOBRA, duration: 3}]}
downtimes: [{machine: DOBRA, start: 10, end: 14, reason: preventive maintenance}]
calendars: [{machine: PINTURA, day_length: 24, work: [6, 22], days: 3}]
```

CSV equivalents live in `examples/metalurgica/csv/`. Modelling notes and
assumptions: [`docs/modelo.md`](docs/modelo.md).

## Project structure

```text
otimizacao-pcp/
├── src/pcp/
│   ├── models.py       # Item, BomLine, LotRule, WorkCenter, Scenario
│   ├── lot_sizing.py   # L4L, EOQ/FOQ, Wagner-Whitin, cost evaluation
│   ├── mrp.py          # low-level codes, explosion, planned orders
│   ├── rccp.py         # rough-cut capacity load
│   ├── scheduling.py   # CP-SAT job shop
│   ├── gantt.py        # matplotlib PNG / plotly HTML
│   ├── io.py           # YAML / CSV loaders, shift calendars
│   └── cli.py          # `pcp` command
├── examples/metalurgica/   # synthetic scenario (YAML + CSV)
├── docs/                   # model notes, sample Gantt
├── tests/
└── .github/workflows/ci.yml
```

## Tests

```bash
ruff check . && ruff format --check .
pytest --cov=pcp --cov-report=term-missing
```

44 tests, 99% line coverage, including:

* Wagner-Whitin equals an exhaustive search over all order patterns (textbook
  instance = 580 and 8 random instances);
* a two-level MRP solved by hand (netting, safety stock, scheduled receipts,
  scrap, past-due expedite, common components, cycle detection);
* CP-SAT reaches the known optimum (makespan 11) of the 3×3 instance from the
  OR-Tools documentation, and the optimal single-machine weighted tardiness
  found by enumerating all 120 sequences;
* downtime windows, release dates, and the lexicographic objective;
* CLI runs end to end on the example and writes CSV/PNG/HTML.

## License

MIT © 2026 Kauan Victor Marques

---

**Resumo (PT-BR):** ferramenta de PCP em Python — explosão MRP com estrutura
multinível, lead time e dimensionamento de lotes (lote a lote, LEC e
Wagner-Whitin), verificação de capacidade (RCCP) e programação job-shop com
OR-Tools CP-SAT (makespan, atraso ponderado, calendários de máquina), com
gráfico de Gantt em PNG e HTML. Entradas em YAML/CSV; exemplo sintético de
uma metalúrgica fictícia.
