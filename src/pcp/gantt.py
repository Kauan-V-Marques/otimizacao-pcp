"""Gantt charts for a :class:`~pcp.scheduling.ScheduleResult`.

* ``gantt_png``  - static chart (matplotlib, Agg backend, no display needed).
* ``gantt_html`` - interactive chart (plotly, self-contained HTML).
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import plotly.graph_objects as go  # noqa: E402

from .scheduling import ScheduleResult  # noqa: E402

# Colour-blind-friendly qualitative palette (Okabe-Ito + extras)
PALETTE = [
    "#0072B2",
    "#E69F00",
    "#009E73",
    "#CC79A7",
    "#56B4E9",
    "#D55E00",
    "#F0E442",
    "#882255",
    "#332288",
    "#88CCEE",
    "#117733",
    "#AA4499",
]
DOWNTIME_COLOR = "#BBBBBB"


def _colors(jobs: list[str]) -> dict[str, str]:
    return {j: PALETTE[i % len(PALETTE)] for i, j in enumerate(sorted(jobs))}


def gantt_png(result: ScheduleResult, path: str | Path, time_unit: str = "h", title: str | None = None) -> Path:
    tasks = result.tasks
    machines = sorted(set(tasks.machine) | {d.machine for d in result.downtimes})
    colors = _colors(list(tasks.job.unique()))
    fig, ax = plt.subplots(figsize=(11, 0.6 * len(machines) + 1.8))
    ypos = {m: i for i, m in enumerate(reversed(machines))}
    for d in result.downtimes:
        ax.barh(ypos[d.machine], d.end - d.start, left=d.start, color=DOWNTIME_COLOR, hatch="//", edgecolor="white")
    for row in tasks.itertuples():
        ax.barh(ypos[row.machine], row.duration, left=row.start, color=colors[row.job], edgecolor="white")
        if row.duration >= max(1, result.makespan / 40):
            ax.text(row.start + row.duration / 2, ypos[row.machine], row.job, ha="center", va="center", fontsize=7)
    ax.set_yticks(list(ypos.values()), list(ypos.keys()))
    ax.set_xlabel(f"time ({time_unit})")
    ax.axvline(result.makespan, color="#444444", linestyle="--", linewidth=1)
    ax.set_xlim(0, result.makespan * 1.05 + 1)  # off-shift windows after the end are not of interest
    ax.set_title(title or f"Schedule - objective: {result.objective}, makespan = {result.makespan} {time_unit}")
    ax.spines[["top", "right"]].set_visible(False)
    handles = [plt.Rectangle((0, 0), 1, 1, color=c) for c in colors.values()]
    labels = list(colors.keys())
    if result.downtimes:
        handles.append(plt.Rectangle((0, 0), 1, 1, color=DOWNTIME_COLOR, hatch="//"))
        labels.append("downtime")
    ax.legend(handles, labels, ncol=min(len(labels), 9), fontsize=7, loc="upper center", bbox_to_anchor=(0.5, -0.18))
    fig.tight_layout()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=130)
    plt.close(fig)
    return path


def gantt_html(result: ScheduleResult, path: str | Path, time_unit: str = "h", title: str | None = None) -> Path:
    tasks = result.tasks
    colors = _colors(list(tasks.job.unique()))
    fig = go.Figure()
    for job in sorted(tasks.job.unique()):
        t = tasks[tasks.job == job]
        fig.add_trace(
            go.Bar(
                y=t.machine,
                x=t.duration,
                base=t.start,
                orientation="h",
                name=job,
                marker_color=colors[job],
                customdata=t[["op", "start", "end"]].to_numpy(),
                hovertemplate=f"{job} op %{{customdata[0]}}<br>%{{customdata[1]}}–%{{customdata[2]}} {time_unit}"
                "<extra>%{y}</extra>",
            )
        )
    if result.downtimes:
        fig.add_trace(
            go.Bar(
                y=[d.machine for d in result.downtimes],
                x=[d.end - d.start for d in result.downtimes],
                base=[d.start for d in result.downtimes],
                orientation="h",
                name="downtime",
                marker_color=DOWNTIME_COLOR,
                marker_pattern_shape="/",
                hovertext=[d.reason for d in result.downtimes],
            )
        )
    fig.add_vline(x=result.makespan, line_dash="dash", line_color="#444444")
    fig.update_layout(
        barmode="overlay",
        title=title or f"Schedule - objective: {result.objective}, makespan = {result.makespan} {time_unit}",
        xaxis_title=f"time ({time_unit})",
        xaxis_range=[0, result.makespan * 1.05 + 1],
        yaxis={"categoryorder": "category descending"},
        template="plotly_white",
        legend_title="job",
    )
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.write_html(path, include_plotlyjs=True, full_html=True)
    return path
