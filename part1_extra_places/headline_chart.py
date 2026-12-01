"""Draw the front-page chart from the output of headline.py.

    pip install -e ".[chart]"
    python part1_extra_places/headline_chart.py

Runs headline.py for the whole sample, for 2023 to 2025 and for 2026, reads the figures it
prints and saves results/fig_headline.png. It does no settlement of its own, so the chart
cannot drift from the headline command. It needs the same data as headline.py.
"""
from __future__ import annotations

import contextlib
import io
import re
import sys
from pathlib import Path

import headline
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "results" / "fig_headline.png"
PERIODS = [
    ("2023 to 2026", []),
    ("2023 to 2025", ["--end", "2025-12-31"]),
    ("2026 only", ["--start", "2026-01-01"]),
]
INK, INK2, GRID, SURF = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"
BLUE, ORANGE = "#2a78d6", "#eb6834"


def find(pattern: str, text: str) -> tuple[str, ...]:
    match = re.search(pattern, text, re.MULTILINE)
    if match is None:
        raise SystemExit(f"headline.py output has changed, nothing matches: {pattern}")
    return match.groups()


def run(args: list[str]) -> dict:
    saved, sys.argv = sys.argv, ["headline.py", *args]
    buffer = io.StringIO()
    try:
        with contextlib.redirect_stdout(buffer):
            headline.main()
    finally:
        sys.argv = saved
    text = buffer.getvalue()
    number = r"\s*([+-]?[\d.]+)"
    interval = rf"%\s+\[{number},{number}\]"
    races, bets = find(r"^([\d,]+) races, ([\d,]+) settled runners", text)
    std = find(rf"^\s+1\s+best STANDARD-TERMS offer available{number}{interval}", text)
    most = find(rf"^\s+2\s+MOST PLACES available{number}{interval}", text)
    (gain,) = find(rf"A\. REALISABLE.*?{number}pp", text)
    gain_ci = find(rf"95% CI on gain A.*?\[{number},{number}\]pp", text)
    return {
        "races": int(races.replace(",", "")),
        "bets": int(bets.replace(",", "")),
        "std": tuple(float(v) for v in std),
        "most": tuple(float(v) for v in most),
        "gain": float(gain),
        "gain_ci": tuple(float(v) for v in gain_ci),
    }


def draw(rows: list[tuple[str, dict]]) -> None:
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10})
    fig, ax = plt.subplots(figsize=(9.6, 5.4), dpi=160)
    fig.patch.set_facecolor(SURF)
    ax.set_facecolor(SURF)
    series = [
        ("std", -0.11, BLUE, "D", "Best standard terms available", "right", -0.07),
        ("most", 0.11, ORANGE, "o", "Most places available", "left", 0.07),
    ]
    for key, offset, colour, marker, label, align, nudge in series:
        for i, (_, row) in enumerate(rows):
            value, low, high = row[key]
            x = i + offset
            ax.vlines(x, low, high, color=colour, lw=2, alpha=0.45)
            ax.scatter(x, value, s=70, color=colour, marker=marker, edgecolor=SURF,
                       linewidth=2, zorder=3, label=label if i == 0 else None)
            ax.text(x + nudge, value, f"{value:.1f}%", color=INK, fontsize=9.5,
                    va="center", ha=align)
    ax.axhline(0, color=INK2, lw=1, ls=(0, (4, 3)))
    ax.text(len(rows) - 0.55, 0.3, "Break even", color=INK2, fontsize=9, va="bottom",
            ha="right")
    bottom = min(row[key][1] for _, row in rows for key in ("std", "most")) - 4
    for i, (_, row) in enumerate(rows):
        ax.text(i, bottom + 0.6, f"{row['races']:,} races\n{row['bets']:,} runners",
                color=INK2, fontsize=8.5, ha="center", va="bottom")
    ax.set_xticks(range(len(rows)))
    ax.set_xticklabels([name for name, _ in rows], color=INK2)
    ax.set_xlim(-0.55, len(rows) - 0.45)
    ax.set_ylim(bottom, 7)
    ax.set_yticks(range(-20, 1, 5))
    ax.yaxis.grid(True, color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=INK2, length=0)
    ax.set_ylabel("Return per bet (%)", color=INK2)
    fig.suptitle("Extra places lost less than standard terms. Both still lost", x=0.065,
                 y=0.975, ha="left", fontsize=13.5, fontweight="bold", color=INK)
    ax.set_title("Return per bet, 16+ runner handicaps, against the best standard terms "
                 "actually available", loc="left", fontsize=9.5, color=INK2, pad=10)
    legend = ax.legend(loc="upper left", frameon=False, fontsize=9, ncol=2)
    for entry in legend.get_texts():
        entry.set_color(INK2)
    fig.text(0.065, 0.025, "Bars are 95% intervals for each return, not for the gain between "
             "them. The 2026 results had already been seen.", fontsize=8.5, color=INK2)
    fig.subplots_adjust(left=0.08, right=0.97, top=0.85, bottom=0.14)
    OUT.parent.mkdir(exist_ok=True)
    fig.savefig(OUT, facecolor=SURF)


def main() -> None:
    rows = []
    for name, args in PERIODS:
        row = run(args)
        rows.append((name, row))
        print(f"{name:<14} races {row['races']:>5,}  runners {row['bets']:>6,}  "
              f"standard {row['std']}  most {row['most']}  "
              f"gain {row['gain']:+.2f} {row['gain_ci']}", flush=True)
    draw(rows)
    print(f"saved {OUT}")


if __name__ == "__main__":
    main()
