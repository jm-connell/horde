"""Baselines on disk, what differs between two runs, and the report tables."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .cassette import slug

#: The scores CI must reproduce, one file per recorded model (committed).
BASELINES = Path(__file__).parent / "baselines"


def baseline_path(kind: str, model: str) -> Path:
    return BASELINES / f"{kind}.{slug(model)}.json"


def load_baselines() -> list[dict[str, Any]]:
    return [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted(BASELINES.glob("*.json"))
    ]


def write_baseline(result: dict[str, Any]) -> None:
    BASELINES.mkdir(parents=True, exist_ok=True)
    text = json.dumps(result, indent=1, ensure_ascii=False)
    path = baseline_path(result["kind"], result["model"])
    path.write_text(text + "\n", encoding="utf-8", newline="\n")


def differences(old: Any, new: Any, where: str = "") -> list[str]:
    """One line per value that differs between two results."""
    if isinstance(old, dict) and isinstance(new, dict):
        out: list[str] = []
        for key in sorted(old.keys() | new.keys()):
            at = f"{where} / {key}" if where else str(key)
            if key not in old:
                out.append(f"{at}: new")
            elif key not in new:
                out.append(f"{at}: gone")
            else:
                out += differences(old[key], new[key], at)
        return out
    return [] if old == new else [f"{where}: {_short(old)} → {_short(new)}"]


def _short(value: Any) -> str:
    text = str(value)
    return text if len(text) <= 120 else text[:117] + "…"


def _pct(value: float) -> str:
    return f"{round(value * 100)}%"


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
    return lines + ["| " + " | ".join(row) + " |" for row in rows]


def _search_tables(results: list[dict[str, Any]]) -> list[str]:
    first = results[0]["metrics"]
    answerable = first["hybrid"]["all"]["n"]
    unanswerable = first["hybrid"].get("none", {}).get("n", 0)
    lines = [
        "## Search quality",
        "",
        f"How often a right video is in the first results, over {answerable} "
        f"queries with a known answer. *Model alone* is the embedding model's "
        "own ranking; *Search* is what Horde returns (keywords, embeddings and "
        f"its thresholds). The last column is the average number of results "
        f"for {unanswerable} queries that nothing in the library answers.",
        "",
    ]
    rows = []
    off = first["keyword"]
    rows.append(
        ["AI off (keywords only)", "", "", "", ""]
        + [_pct(off["all"][k]) for k in ("top1", "top3", "top10")]
        + [str(off.get("none", {}).get("returned", ""))]
    )
    for result in results:
        m = result["metrics"]
        rows.append(
            [f"`{result['model']}`", str(result["dim"])]
            + [_pct(m["semantic"]["all"][k]) for k in ("top1", "top3", "top10")]
            + [_pct(m["hybrid"]["all"][k]) for k in ("top1", "top3", "top10")]
            + [str(m["hybrid"].get("none", {}).get("returned", ""))]
        )
    lines += _table(
        [
            "Embedding model",
            "Dims",
            "Model alone: top 1",
            "top 3",
            "top 10",
            "Search: top 1",
            "top 3",
            "top 10",
            "Results when nothing matches",
        ],
        rows,
    )
    for result in results:
        m = result["metrics"]
        kinds = [k for k in m["hybrid"] if k not in ("all", "none")] + ["all"]
        lines += ["", f"### `{result['model']}` by kind of query", ""]
        lines += _table(
            [
                "Kind",
                "Queries",
                "AI off: top 10",
                "Model alone: top 1",
                "top 10",
                "Search: top 1",
                "top 3",
                "top 10",
            ],
            [
                [
                    kind,
                    str(m["hybrid"][kind]["n"]),
                    _pct(m["keyword"][kind]["top10"]),
                    _pct(m["semantic"][kind]["top1"]),
                    _pct(m["semantic"][kind]["top10"]),
                    _pct(m["hybrid"][kind]["top1"]),
                    _pct(m["hybrid"][kind]["top3"]),
                    _pct(m["hybrid"][kind]["top10"]),
                ]
                for kind in kinds
            ],
        )
        missed = [
            f"`{q}`"
            for q, record in result["queries"].items()
            if record["hybrid"]["ranks"] and not any(record["hybrid"]["ranks"])
        ]
        if missed:
            lines += ["", f"Search missed {len(missed)}: " + " · ".join(missed)]
    return lines


def _summary_table(results: list[dict[str, Any]]) -> list[str]:
    n = results[0]["metrics"]["n"]
    lines = [
        "## Summary quality",
        "",
        f"Over {n} videos whose captions have a list of facts a summary must "
        "state, and of wordings it must not use (the sponsor, a claim the "
        "captions refute). Cost and time are what the provider reported and "
        "took when the summaries were recorded.",
        "",
    ]
    return lines + _table(
        [
            "Chat model",
            "Length",
            "Facts covered",
            "No sponsor or refuted claim",
            "Length in range",
            "Opens with the substance",
            "Cost of 1,000 summaries",
            "Seconds each (median)",
        ],
        [
            [f"`{result['model']}`", result["length"]]
            + [
                _pct(result["metrics"][k])
                for k in ("coverage", "clean", "length_ok", "opening_ok")
            ]
            + _usage_cells(result["usage"])
            for result in results
        ],
    )


def _usage_cells(usage: dict[str, Any]) -> list[str]:
    # Only some providers say what a request cost.
    cost = f"${usage['usd_per_1000']:.2f}" if usage["usd_per_1000"] else ""
    return [cost, str(usage["median_seconds"])]


def render(results: list[dict[str, Any]]) -> str:
    """The results as Markdown: one search table and one summary table."""
    search = [r for r in results if r["kind"] == "search"]
    summaries = [r for r in results if r["kind"] == "summary"]
    lines: list[str] = []
    if search:
        lines += _search_tables(search)
    if summaries:
        lines += ([""] if lines else []) + _summary_table(summaries)
    return "\n".join(lines) + "\n"
