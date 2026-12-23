# Model notes

## MRP

For each item, processed in low-level-code order (an item is planned only
after every parent that uses it):

| symbol | meaning |
|---|---|
| `GR[t]` | gross requirements = MPS demand + Σ parent releases × qty × (1 + scrap) |
| `SR[t]` | scheduled receipts (open orders) |
| `NR[t]` | net requirements = what is missing to keep `POH ≥ SS` |
| `POR[t]` | planned order receipts = lot sizing applied to `NR` |
| `POH[t]` | `POH[t-1] + SR[t] + POR[t] − GR[t]` |
| `PORel[t]` | `POR[t + LT]` |

* **Low-level code**: deepest level where the item appears; computed by DFS,
  which also detects BOM cycles.
* **Past due**: if `t − LT < 1` the order should already have been released.
  The quantity is reported as an expedite order, exploded to components in
  period 1 and loaded on capacity in period 1, but kept out of the regular
  release row so the planner sees it.
* **EOQ in MRP**: `D` = average gross requirement per period, `S` = setup
  cost, `H` = holding cost per unit per period; the EOQ (rounded) is used as a
  fixed order quantity, ordering multiples of it when needed.

## Wagner-Whitin

`F(j) = min_{i<j} F(i) + S + H · Σ_{t=i}^{j-1} (t − i) · d_t`, `F(0) = 0`.
Holding is charged on end-of-period stock. Periods with zero requirement never
start an order. Complexity O(T²) (with an O(T) inner sum – fine for planning
horizons of tens of periods).

## RCCP

Load = Σ (setup + run × quantity) of each routing step, placed in the release
period. It is a *rough-cut* check: it does not spread load across the lead
time or sequence operations – that is the scheduler's job.

## Job-shop CP-SAT

* Variables: start/end per operation, interval of fixed duration.
* Constraints: precedence inside a job, `NoOverlap` per machine, job release.
* Machine calendars: downtime windows (maintenance, off-shift) are fixed
  intervals in the machine's `NoOverlap`, so operations are non-preemptive
  and cannot run across a downtime. Shift calendars are expanded into such
  windows by `io.shift_downtimes`.
* Objectives: `Cmax`; `Σ wⱼ·Tⱼ` with `Tⱼ ≥ Cⱼ − dⱼ, Tⱼ ≥ 0` (weights scaled
  ×100 to integers); `lex` solves tardiness first, then adds
  `Σ wⱼ·Tⱼ ≤ best` and minimises `Cmax`.
* Horizon = Σ durations + max release + last downtime end (always feasible).

## Not modelled

Sequence-dependent setups, alternative machines, finite-capacity MRP,
multi-resource operations, transfer batches. These are natural extensions of
the CP-SAT model (optional intervals for alternatives, circuit constraints for
setups).
