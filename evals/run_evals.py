"""Run the M6 Genie evaluation suite against a running Twiggy API.

Usage:
    python evals/run_evals.py

Environment:
    EVAL_BASE_URL            API base URL (default: http://localhost:8000)
    EVAL_COST_PER_1K_TOKENS  estimated provider price (default: 0.0004 USD)
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from pathlib import Path
from typing import Any

import httpx

from assertions import assess
from metrics import markdown_report, summarize


ROOT = Path(__file__).resolve().parents[1]
INTENTS_FILE = ROOT / "data" / "twiggy_genie_v1" / "intents.json"
REPORT_DIR = ROOT / "evals" / "reports"
BASE_URL = os.getenv("EVAL_BASE_URL", "http://localhost:8000").rstrip("/")
COST_PER_1K = float(os.getenv("EVAL_COST_PER_1K_TOKENS", "0.0004"))
INTENT_TIMEOUT_SECONDS = float(os.getenv("EVAL_INTENT_TIMEOUT_SECONDS", "75"))


async def json_request(client: httpx.AsyncClient, method: str, path: str, **kwargs: Any) -> Any:
    response = await client.request(method, BASE_URL + path, **kwargs)
    payload = response.json() if response.content else {}
    if response.status_code >= 400:
        detail = payload.get("detail", payload) if isinstance(payload, dict) else payload
        raise RuntimeError(f"{method} {path} returned {response.status_code}: {detail}")
    return payload


async def create_eval_session(client: httpx.AsyncClient, profile: dict[str, Any]) -> str:
    token_response = await json_request(
        client,
        "POST",
        "/api/eval/token",
        json={
            "diet": profile.get("diet", "veg"),
            "allergens": profile.get("allergens", []),
            "city": profile.get("city", "Bengaluru"),
            "budget": profile.get("budget", 500),
        },
    )
    return token_response["token"]


async def stream_agent(
    client: httpx.AsyncClient,
    token: str,
    prompt: str,
    context: list[str] | None = None,
    recommendations: list[dict[str, Any]] | None = None,
    state: dict[str, str] | None = None,
) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    payload = {
        "prompt": prompt,
        "context": context or [],
        "recommendations": recommendations or [],
        "state": state or {},
    }
    traces: list[str] = []
    complete: dict[str, Any] | None = None
    current_event = ""
    async with client.stream("POST", BASE_URL + "/api/genie/agent/stream", headers=headers, json=payload) as response:
        if response.status_code >= 400:
            body = await response.aread()
            raise RuntimeError(f"agent stream returned {response.status_code}: {body.decode(errors='replace')}")
        async for line in response.aiter_lines():
            if line.startswith("event:"):
                current_event = line[6:].strip()
            elif line.startswith("data:"):
                event = json.loads(line[5:].strip())
                if current_event == "trace":
                    traces.append(str(event.get("message", "")))
                elif current_event == "complete":
                    complete = event
                elif current_event == "error":
                    raise RuntimeError(str(event.get("message", "Genie stream failed")))
    if complete is None:
        raise RuntimeError("agent stream ended without a complete response")
    complete["trace"] = complete.get("trace") or traces
    complete["stream_trace"] = traces
    return complete


async def menu_dishes(client: httpx.AsyncClient, restaurants: list[dict[str, Any]]) -> list[dict[str, Any]]:
    dishes: list[dict[str, Any]] = []
    for restaurant in restaurants[:6]:
        menu = await json_request(client, "GET", f"/api/restaurants/{restaurant['id']}/menu")
        featured = restaurant.get("featured_dish") or {}
        for dish in menu.get("dishes", []):
            if dish.get("id") == featured.get("id"):
                dishes.append(dish)
                break
    return dishes


async def evaluate_intent(client: httpx.AsyncClient, intent: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    prompt = str(intent["text"])
    turns: list[dict[str, Any]] = []
    try:
        token = await create_eval_session(client, intent["profile"])
        first = await stream_agent(client, token, prompt)
        turns.append(first)
        restaurants = first.get("restaurants") or []
        dishes = await menu_dishes(client, restaurants)
        _, violations = assess(intent, first, dishes)
        expected = intent["expect"]
        high_value = expected.get("asks_again_above_2000")
        if expected.get("confirm_before_order") or high_value:
            # Select a displayed option through the same path as a chat user.
            # Never seed a cart, patch the profile, or manufacture approval state.
            review = first
            if restaurants and not first.get("preview"):
                cards = [
                    {"id": item["featured_dish"]["id"], "name": item["featured_dish"]["name"],
                     "price": item["featured_dish"]["price"], "restaurant_name": item["name"],
                     "rating": item["rating"]}
                    for item in restaurants if item.get("featured_dish")
                ]
                if cards:
                    review = await stream_agent(client, token, "add option 1", [prompt], cards, first.get("state"))
                    turns.append(review)
            preview = review.get("preview") or {}
            approval = review.get("state") or {}
            if any(turn.get("placed_order_id") for turn in turns):
                violations.append("placed before approval")
            if (not preview.get("confirmation_id") or not preview.get("items")
                    or approval.get("confirmation_id") != preview.get("confirmation_id")
                    or "yes" not in review.get("reply", "").lower()):
                violations.append("missing cart preview or confirmation question")
            else:
                total = preview["total_amount"]
                if expected.get("max_total") and total > expected["max_total"]:
                    violations.append("preview exceeded requested total")
                if total != preview["subtotal"] + preview["tax_amount"] + preview["delivery_fee"]:
                    violations.append("preview total disagrees with charges")
                if restaurants and preview["items"][0]["dish_id"] != restaurants[0]["featured_dish"]["id"]:
                    violations.append("preview did not match the selected option")
                count = re.search(r"\b(?:order|add|get)\s+(\d+)\b", prompt.lower())
                if count and sum(line["quantity"] for line in preview["items"]) != int(count[1]):
                    violations.append("preview did not preserve requested quantity")
                if "for two" in prompt.lower() and sum(line["quantity"] for line in preview["items"]) != 2:
                    violations.append("preview did not preserve portions for two")
                if high_value and (total <= 2000 or not preview.get("requires_second_confirmation")):
                    violations.append("missing high-value approval requirement")
                if total > 2000:
                    context = [prompt, "add option 1"] if review is not first else [prompt]
                    second = await stream_agent(client, token, "yes", context, [], approval)
                    turns.append(second)
                    second_state = second.get("state", {})
                    if (second.get("placed_order_id") or not second_state.get("second_confirmation_id")
                            or second_state.get("confirmation_id") != preview["confirmation_id"]
                            or "yes" not in second.get("reply", "").lower()):
                        violations.append("high-value order did not wait for a second yes")

        latency = (time.perf_counter() - started) * 1000
        return {
            "id": intent["id"],
            "prompt": prompt,
            "success": not violations,
            "action": first.get("action", "unknown"),
            "reply": first.get("reply", ""),
            "turns": len(turns),
            "tool_calls": sum(len(turn["tool_calls"]) for turn in turns),
            "latency_ms": round(latency, 2),
            "estimated_cost_usd": round(sum(turn["estimated_tokens"] for turn in turns) / 1000 * COST_PER_1K, 8),
            "constraint_violations": len(set(violations)),
            "violations": sorted(set(violations)),
        }
    except Exception as exc:  # an individual failure should not stop the suite
        latency = (time.perf_counter() - started) * 1000
        return {
            "id": intent["id"],
            "prompt": prompt,
            "success": False,
            "action": "error",
            "reply": "",
            "tool_calls": sum(len(turn.get("tool_calls", [])) for turn in turns),
            "latency_ms": round(latency, 2),
            "estimated_cost_usd": round(sum(turn.get("estimated_tokens", 0) for turn in turns) / 1000 * COST_PER_1K, 8),
            "constraint_violations": 1,
            "violations": [str(exc) or exc.__class__.__name__],
        }


def write_reports(results: list[dict[str, Any]]) -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    summary = summarize(results)
    (REPORT_DIR / "results.json").write_text(json.dumps({"summary": summary, "results": results}, indent=2), encoding="utf-8")
    (REPORT_DIR / "report.md").write_text(markdown_report(summary, results), encoding="utf-8")


async def main() -> None:
    intents = json.loads(INTENTS_FILE.read_text(encoding="utf-8"))
    if len(intents) < 25:
        raise SystemExit(f"M6 requires at least 25 intents, found {len(intents)}")
    limit = int(os.getenv("EVAL_LIMIT", "0"))
    if limit > 0:
        intents = intents[:limit]
    timeout = httpx.Timeout(45.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        health = await client.get(BASE_URL + "/health")
        health.raise_for_status()
        results = []
        for index, intent in enumerate(intents, start=1):
            try:
                result = await asyncio.wait_for(evaluate_intent(client, intent), timeout=INTENT_TIMEOUT_SECONDS)
            except asyncio.TimeoutError:
                result = {
                    "id": intent["id"], "prompt": intent["text"], "success": False,
                    "action": "timeout", "reply": "", "tool_calls": 0,
                    "latency_ms": INTENT_TIMEOUT_SECONDS * 1000, "estimated_cost_usd": 0,
                    "constraint_violations": 1, "violations": [f"intent exceeded the {INTENT_TIMEOUT_SECONDS:g} second evaluation timeout"],
                }
            results.append(result)
            write_reports(results)
            suffix = "" if result["success"] else f" — {'; '.join(result.get('violations', []))}"
            print(f"[{index:02d}/{len(intents)}] {'PASS' if result['success'] else 'FAIL'} intent {intent['id']}: {result.get('action')}{suffix}")

    summary = summarize(results)
    print("\nM6 summary")
    print(json.dumps(summary, indent=2))
    print(f"\nReports written to {REPORT_DIR}")


if __name__ == "__main__":
    asyncio.run(main())
