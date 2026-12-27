"""Reproducible direct evaluation of Twiggy's Streamable HTTP MCP server.

Run the API first, then execute this file with the backend virtualenv:

    .\\backend\\.venv\\Scripts\\python.exe evals\\mcp_eval.py

This intentionally tests the MCP endpoint instead of Genie REST routes. It
creates fresh evaluation users, so it does not depend on an existing browser
session or cart.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, AsyncIterator
from uuid import uuid4

import httpx
import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


REQUIRED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}
MCP_PROTOCOL_VERSION = "2025-03-26"


@dataclass
class Report:
    passed: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)

    def check(self, condition: bool, name: str, detail: str = "") -> None:
        if condition:
            self.passed.append(name)
            print(f"PASS {name}")
        else:
            message = f"{name}: {detail}" if detail else name
            self.failed.append(message)
            print(f"FAIL {message}")


def _content_error(result: Any) -> str:
    for block in getattr(result, "content", []) or []:
        text = getattr(block, "text", None)
        if text:
            return str(text)
    return "MCP tool returned an error"


def _structured(result: Any) -> dict[str, Any]:
    value = getattr(result, "structured_content", None)
    if isinstance(value, dict):
        return value
    for block in getattr(result, "content", []) or []:
        text = getattr(block, "text", None)
        if text:
            try:
                parsed = json.loads(text)
            except (TypeError, ValueError):
                continue
            if isinstance(parsed, dict):
                return parsed
    return {}


async def call_tool(
    session: ClientSession,
    name: str,
    arguments: dict[str, Any] | None = None,
    *,
    expect_error: bool = False,
) -> dict[str, Any]:
    try:
        result = await session.call_tool(name, arguments or {})
    except Exception as exc:  # transport and protocol errors are useful test output
        if expect_error:
            return {"_error": str(exc)}
        raise RuntimeError(f"{name} failed: {exc}") from exc
    if getattr(result, "is_error", False):
        message = _content_error(result)
        if expect_error:
            return {"_error": message}
        raise RuntimeError(f"{name} failed: {message}")
    return _structured(result)


@asynccontextmanager
async def mcp_session(base_url: str, token: str) -> AsyncIterator[ClientSession]:
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx2.AsyncClient(headers=headers, timeout=30.0) as http_client:
        async with streamable_http_client(f"{base_url.rstrip('/')}/mcp", http_client=http_client) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()
                yield session


async def create_token(client: httpx.AsyncClient, base_url: str, profile: dict[str, Any]) -> str:
    response = await client.post(f"{base_url.rstrip('/')}/api/eval/token", json=profile)
    response.raise_for_status()
    token = response.json().get("token")
    if not token:
        raise RuntimeError("/api/eval/token did not return a token")
    return str(token)


async def unauthenticated_request(client: httpx.AsyncClient, base_url: str) -> int:
    response = await client.post(
        f"{base_url.rstrip('/')}/mcp",
        headers={"Accept": "application/json, text/event-stream", "Content-Type": "application/json"},
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "twiggy-mcp-eval", "version": "1.0"},
            },
        },
    )
    return response.status_code


async def find_dishes(session: ClientSession) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return one safe and one deliberately unsafe dish from open menus."""
    search = await call_tool(session, "search_restaurants", {
        "city": "Mumbai", "diet": "veg", "max_price": 500, "max_eta": 40,
    })
    restaurants = search.get("restaurants", [])
    if not restaurants:
        raise RuntimeError("search_restaurants returned no restaurants")

    safe: dict[str, Any] | None = None
    unsafe: dict[str, Any] | None = None
    for restaurant in restaurants:
        menu = await call_tool(session, "get_menu", {"restaurant_id": restaurant["id"]})
        for dish in menu.get("dishes", []):
            allergens = {str(item).lower() for item in dish.get("allergens", [])}
            if safe is None and dish.get("veg_type") == "veg" and not ({"peanut", "groundnut"} & allergens) and dish.get("price", 999999) <= 300:
                safe = dish
            if unsafe is None and (dish.get("veg_type") != "veg" or "peanut" in allergens or "groundnut" in allergens):
                unsafe = dish
        if safe and unsafe:
            break
    if safe is None or unsafe is None:
        raise RuntimeError("could not find both safe and unsafe seeded dishes")
    return safe, unsafe


async def run(base_url: str) -> Report:
    report = Report()
    async with httpx.AsyncClient(timeout=30.0) as http_client:
        unauth_status = await unauthenticated_request(http_client, base_url)
        report.check(unauth_status == 401, "rejects unauthenticated MCP requests", str(unauth_status))

        profile_a = {"diet": "veg", "allergens": ["peanut"], "city": "Mumbai", "budget": 500}
        profile_b = {"diet": "nonveg", "allergens": [], "city": "Delhi", "budget": 1000}
        profile_high = {"diet": "veg", "allergens": [], "city": "Mumbai", "budget": 5000}
        token_a = await create_token(http_client, base_url, profile_a)
        token_b = await create_token(http_client, base_url, profile_b)
        token_high = await create_token(http_client, base_url, profile_high)

        async with mcp_session(base_url, token_a) as session_a:
            tools = await session_a.list_tools()
            tool_names = {tool.name for tool in tools.tools}
            report.check(REQUIRED_TOOLS.issubset(tool_names), "exposes all required MCP tools", str(sorted(tool_names)))

            safe, unsafe = await find_dishes(session_a)
            blocked = await call_tool(session_a, "add_to_cart", {"dish_id": unsafe["id"], "quantity": 1, "max_total": 500}, expect_error=True)
            report.check("_error" in blocked, "rejects diet or allergen-incompatible dishes", str(blocked))

            cart = await call_tool(session_a, "add_to_cart", {"dish_id": safe["id"], "quantity": 1, "max_total": 500})
            report.check(bool(cart.get("items")), "adds a permitted dish to the authenticated cart")
            viewed = await call_tool(session_a, "view_cart")
            report.check(any(item.get("dish_id") == safe["id"] for item in viewed.get("items", [])), "returns the authenticated user's cart")

            preview = await call_tool(session_a, "preview_order", {"max_total": 500})
            confirmation_id = preview.get("confirmation_id")
            report.check(bool(confirmation_id), "preview_order returns a confirmation id")

            invalid = await call_tool(session_a, "place_order", {"confirmation_id": str(uuid4())}, expect_error=True)
            report.check("_error" in invalid, "rejects place_order without a valid confirmation id", str(invalid))
            order = await call_tool(session_a, "place_order", {"confirmation_id": confirmation_id})
            order_id = order.get("id")
            report.check(bool(order_id and order.get("status") == "PLACED"), "places an order with a valid confirmation id")
            tracked = await call_tool(session_a, "track_order", {"order_id": order_id})
            report.check(tracked.get("id") == order_id, "tracks an order owned by the user")

        async with mcp_session(base_url, token_b) as session_b:
            other_cart = await call_tool(session_b, "view_cart")
            report.check(not other_cart.get("items"), "isolates carts between users")
            other_order = await call_tool(session_b, "track_order", {"order_id": order_id}, expect_error=True)
            report.check("_error" in other_order, "isolates orders between users", str(other_order))

        async with mcp_session(base_url, token_high) as high_session:
            high_safe, _ = await find_dishes(high_session)
            high_cart = await call_tool(high_session, "add_to_cart", {"dish_id": high_safe["id"], "quantity": 10, "max_total": 5000})
            report.check(bool(high_cart.get("items")), "builds a high-value cart")
            high_preview = await call_tool(high_session, "preview_order", {"max_total": 5000})
            high_confirmation = high_preview.get("confirmation_id")
            requires_second = bool(high_preview.get("requires_second_confirmation"))
            report.check(requires_second, "requires a second confirmation above ₹2,000", str(high_preview))
            first_place = await call_tool(high_session, "place_order", {"confirmation_id": high_confirmation}, expect_error=True)
            report.check("_error" in first_place, "blocks high-value placement before second confirmation", str(first_place))
            second = await call_tool(high_session, "confirm_high_value_order", {"confirmation_id": high_confirmation})
            second_id = second.get("second_confirmation_id")
            report.check(bool(second_id), "creates the high-value second confirmation")
            high_order = await call_tool(high_session, "place_order", {
                "confirmation_id": high_confirmation,
                "second_confirmation_id": second_id,
            })
            report.check(bool(high_order.get("id")), "places high-value order after both confirmations")
    return report


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://localhost:8000", help="Twiggy API base URL")
    args = parser.parse_args()
    try:
        report = await run(args.api)
    except Exception as exc:
        print(f"MCP evaluation could not complete: {exc}", file=sys.stderr)
        return 2
    summary = {
        "passed": len(report.passed),
        "failed": len(report.failed),
        "success": not report.failed,
        "failures": report.failed,
    }
    print("\nDirect MCP evaluation summary")
    print(json.dumps(summary, indent=2))
    return 0 if not report.failed else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
