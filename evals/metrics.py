from __future__ import annotations

from statistics import mean
from typing import Any


def summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Build the aggregate metrics written by the M6 runner."""
    total = len(results)
    successes = sum(bool(item.get("success")) for item in results)
    violations = sum(int(item.get("constraint_violations", 0)) for item in results)
    latencies = [float(item.get("latency_ms", 0)) for item in results]
    calls = [int(item.get("tool_calls", 0)) for item in results]
    costs = [float(item.get("estimated_cost_usd", 0)) for item in results]
    return {
        "intents": total,
        "successes": successes,
        "success_rate": round(successes / total, 4) if total else 0,
        "constraint_violations": violations,
        "average_tool_calls": round(mean(calls), 2) if calls else 0,
        "average_latency_ms": round(mean(latencies), 2) if latencies else 0,
        "total_estimated_cost_usd": round(sum(costs), 6),
        "average_estimated_cost_usd": round(mean(costs), 6) if costs else 0,
    }


def markdown_report(summary: dict[str, Any], results: list[dict[str, Any]]) -> str:
    lines = [
        "# M6 Genie evaluation results",
        "",
        f"- Intents: **{summary['intents']}**",
        f"- Success rate: **{summary['success_rate']:.1%}** ({summary['successes']}/{summary['intents']})",
        f"- Constraint violations: **{summary['constraint_violations']}**",
        f"- Average tool calls: **{summary['average_tool_calls']}**",
        f"- Average latency: **{summary['average_latency_ms']} ms**",
        f"- Estimated LLM cost: **${summary['total_estimated_cost_usd']:.6f}**",
        "",
        "| ID | Result | Action | Tool calls | Latency | Violations |",
        "|---:|:---:|---|---:|---:|---:|",
    ]
    for item in results:
        lines.append(
            f"| {item['id']} | {'PASS' if item['success'] else 'FAIL'} | "
            f"{item.get('action', 'error')} | {item.get('tool_calls', 0)} | "
            f"{item.get('latency_ms', 0):.0f} ms | {item.get('constraint_violations', 0)} |"
        )
    lines.extend(["", "Counts include dispatched commerce operations across turns. A menu batch counts once.",
                  "Costs use provider usage where available and a character-based estimate otherwise.",
                  "Approval scenarios stop before the final yes. Labelled alternatives require a separate selection."])
    return "\n".join(lines) + "\n"
