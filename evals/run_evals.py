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
    token = token_response["token"]
    headers = {"Authorization": f"Bearer {token}"}
    await json_request(
        client,
        "PATCH",
        "/api/profile",
        headers=headers,
        json={
            "full_name": "Twiggy Evaluation",
            "city": profile.get("city", "Bengaluru"),
            "address": "Evaluation address",
            "diet": profile.get("diet", "veg"),
            "allergens": profile.get("allergens", []),
            "budget": profile.get("budget", 500),
        },
    )
    return token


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
    try:
        token = await create_eval_session(client, intent["profile"])
        first = await stream_agent(client, token, prompt)
        restaurants = first.get("restaurants") or []
        dishes = await menu_dishes(client, restaurants)
        success, violations = assess(intent, first, dishes)
        turns = 1

        # Exercise the confirmation path for intents that explicitly require it.
        # This keeps the evaluation end-to-end while leaving disposable carts
        # isolated to the temporary evaluation user.
        if intent.get("expect", {}).get("confirm_before_order") and restaurants:
            recommendations = [
                {"id": item.get("featured_dish", {}).get("id", ""), "name": item.get("featured_dish", {}).get("name", ""), "rating": item.get("rating", 0)}
                for item in restaurants if item.get("featured_dish")
            ]
            add = await stream_agent(client, token, "add the highest rated one", [prompt], recommendations, first.get("state"))
            turns += 1
            preview = await stream_agent(client, token, "preview my cart", [prompt, "add the highest rated one"], recommendations, add.get("state"))
            turns += 1
            if not any(word in preview.get("reply", "").lower() for word in ("total", "reply yes", "preview")):
                violations.append("confirmation preview was not shown")
                success = False

        if intent.get("expect", {}).get("asks_again_above_2000") and restaurants:
            featured = next((item.get("featured_dish") for item in restaurants if item.get("featured_dish")), None)
            if featured:
                try:
                    await json_request(
                        client,
                        "POST",
                        "/api/cart/items",
                        headers={"Authorization": f"Bearer {token}"},
                        json={"dish_id": featured["id"], "quantity": 10},
                    )
                    preview = await json_request(client, "POST", "/api/orders/preview", headers={"Authorization": f"Bearer {token}"})
                    if not preview.get("requires_second_confirmation"):
                        violations.append("quantity-10 order did not exceed ₹2,000")
                    else:
                        second = await stream_agent(
                            client,
                            token,
                            "yes",
                            [prompt],
                            [],
                            {"confirmation_id": preview["confirmation_id"], "high_value": "true"},
                        )
                        turns += 1
                        if not any(word in second.get("reply", "").lower() for word in ("above", "second confirmation", "again")):
                            violations.append("high-value confirmation was not requested")
                except Exception as exc:
                    violations.append(f"high-value flow failed: {exc}")
            else:
                violations.append("high-value request had no dish to preview")
            success = success and not violations

        latency = (time.perf_counter() - started) * 1000
        response_text = first.get("reply", "")
        estimated_tokens = max(1, (len(prompt) + len(response_text)) // 4)
        return {
            "id": intent["id"],
            "prompt": prompt,
            "success": bool(success),
            "action": first.get("action", "unknown"),
            "reply": response_text,
            "tool_calls": max(turns, len(first.get("trace", [])) - 1),
            "latency_ms": round(latency, 2),
            "estimated_cost_usd": round(estimated_tokens / 1000 * COST_PER_1K, 8),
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
            "tool_calls": 0,
            "latency_ms": round(latency, 2),
            "estimated_cost_usd": 0,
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
