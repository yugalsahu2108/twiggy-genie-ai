from contextvars import ContextVar
import logging
from uuid import UUID

import httpx
from mcp.server.mcpserver import MCPServer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from app.core.config import settings
from app.db.database import AsyncSessionLocal
from app.modules.cart.schemas import AddCartItemRequest
from app.modules.cart.service import add_item_to_cart, view_user_cart
from app.modules.confirmation.service import preview_user_order
from app.modules.dishes.repository import find_restaurant_menu
from app.modules.orders.models import Order
from app.modules.orders.schemas import CancelOrderRequest, PlaceOrderRequest
from app.modules.orders.service import cancel_user_order, place_user_order, track_user_order
from app.modules.restaurants.service import search_restaurants as search_restaurants_service
from app.modules.users.models import Profile, User


logger = logging.getLogger(__name__)


current_mcp_user_id: ContextVar[UUID | None] = ContextVar("current_mcp_user_id", default=None)


def require_mcp_user_id() -> UUID:
    user_id = current_mcp_user_id.get()
    if user_id is None:
        raise RuntimeError("MCP authentication context is missing")
    return user_id


class MCPAuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        # This middleware belongs to the MCP endpoint. Let the normal REST API
        # and browser CORS preflight requests pass through untouched.
        if request.method == "OPTIONS" or (
            not request.url.path.startswith("/mcp")
            and not request.url.path.startswith("/register")
            and not request.url.path.startswith("/.well-known/")
            and request.url.path not in {"/authorize", "/token"}
        ):
            return await call_next(request)

        # MCP Inspector probes these standard discovery routes before opening
        # the authenticated Streamable HTTP session.
        if request.url.path == "/register":
            return JSONResponse(
                {
                    "client_id": "twiggy-mcp-inspector",
                    "redirect_uris": [],
                    "grant_types": ["authorization_code"],
                    "response_types": ["code"],
                    "token_endpoint_auth_method": "none",
                },
                status_code=201,
            )
        if "oauth-protected-resource" in request.url.path:
            return JSONResponse(
                {
                    "resource": f"{str(request.base_url).rstrip('/')}/mcp",
                    "authorization_servers": [],
                }
            )
        if request.url.path.startswith("/.well-known/"):
            return JSONResponse(
                {
                    "issuer": str(request.base_url).rstrip("/"),
                    "authorization_endpoint": f"{str(request.base_url).rstrip('/')}/authorize",
                    "token_endpoint": f"{str(request.base_url).rstrip('/')}/token",
                    "registration_endpoint": f"{str(request.base_url).rstrip('/')}/register",
                    "response_types_supported": ["code"],
                    "grant_types_supported": ["authorization_code"],
                    "code_challenge_methods_supported": ["S256"],
                    "token_endpoint_auth_methods_supported": ["none"],
                    "scopes_supported": [],
                }
            )

        authorization = request.headers.get("authorization", "")
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token:
            return JSONResponse(
                {"error": "Bearer token required"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )

        try:
            from supabase import AsyncClientOptions, acreate_client

            async with httpx.AsyncClient(timeout=10.0) as http_client:
                client = await acreate_client(
                    str(settings.SUPABASE_URL),
                    settings.SUPABASE_PUBLISHABLE_KEY.get_secret_value(),
                    options=AsyncClientOptions(
                        auto_refresh_token=False,
                        persist_session=False,
                        httpx_client=http_client,
                    ),
                )
                user_response = await client.auth.get_user(token)
                if user_response.user is None:
                    raise ValueError("No authenticated user")

            supabase_user_id = UUID(str(user_response.user.id))
            async with AsyncSessionLocal() as db:
                result = await db.execute(
                    select(User).where(User.supabase_user_id == supabase_user_id)
                )
                app_user = result.scalar_one_or_none()
                if app_user is None:
                    app_user = User(
                        supabase_user_id=supabase_user_id,
                        user_type="regular",
                        is_active=True,
                    )
                    db.add(app_user)
                    await db.flush()
                    db.add(
                        Profile(
                            user_id=app_user.id,
                            full_name=(user_response.user.user_metadata or {}).get("full_name"),
                            city="Unknown",
                            diet="veg",
                            allergens=[],
                            budget=500,
                        )
                    )
                    await db.commit()

            context_token = current_mcp_user_id.set(app_user.id)
            try:
                return await call_next(request)
            finally:
                current_mcp_user_id.reset(context_token)
        except Exception:
            logger.exception("MCP authentication or request handling failed")
            return JSONResponse(
                {"error": "Invalid or expired bearer token"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )


mcp_server = MCPServer(
    name="twiggy-genie",
    title="Twiggy Genie MCP Server",
    description="Food ordering tools for Twiggy Genie.",
    version="1.0.0",
)


async def search_restaurants_tool(
    db: AsyncSession,
    *,
    q: str | None = None,
    city: str | None = None,
    cuisine: str | None = None,
    diet: str | None = None,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta: int | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    limit: int = 20,
    offset: int = 0,
) -> dict:
    result = await search_restaurants_service(
        db, q=q, city=city, cuisine=cuisine, diet=diet, max_price=max_price,
        min_rating=min_rating, max_eta=max_eta, latitude=latitude,
        longitude=longitude, limit=limit, offset=offset,
    )
    return result.model_dump(mode="json")


async def get_menu_tool(db: AsyncSession, restaurant_id: str) -> dict:
    restaurant, dishes = await find_restaurant_menu(db, restaurant_id)
    if restaurant is None:
        return {"error": "Restaurant not found"}
    return {
        "restaurant_id": restaurant.id,
        "restaurant_name": restaurant.name,
        "is_open": restaurant.is_open,
        "dishes": [
            {
                "id": dish.id, "name": dish.name, "veg_type": dish.veg_type,
                "jain_friendly": dish.jain_friendly, "spice_level": dish.spice_level,
                "allergens": dish.allergens, "price": dish.price,
                "prep_minutes": dish.prep_minutes, "rating": dish.rating,
            }
            for dish in dishes
        ],
    }


async def add_to_cart_tool(
    db: AsyncSession, user_id: UUID, dish_id: str, quantity: int = 1, *, commit: bool = True,
) -> dict:
    result = await add_item_to_cart(
        db, user_id, AddCartItemRequest(dish_id=dish_id, quantity=quantity), commit=commit
    )
    return result.model_dump(mode="json")


@mcp_server.tool()
async def search_restaurants(
    city: str | None = None,
    cuisine: str | None = None,
    diet: str | None = None,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta: int | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
) -> dict:
    """Search open restaurants using dietary, price, rating, and ETA filters."""
    async with AsyncSessionLocal() as db:
        return await search_restaurants_tool(
            db, city=city, cuisine=cuisine, diet=diet, max_price=max_price,
            min_rating=min_rating, max_eta=max_eta, latitude=latitude,
            longitude=longitude,
        )


@mcp_server.tool()
async def get_menu(restaurant_id: str) -> dict:
    """Return the menu for a restaurant."""
    async with AsyncSessionLocal() as db:
        return await get_menu_tool(db, restaurant_id)


@mcp_server.tool()
async def add_to_cart(dish_id: str, quantity: int = 1) -> dict:
    """Add a dish to the authenticated user's cart with guardrails applied."""
    async with AsyncSessionLocal() as db:
        return await add_to_cart_tool(db, require_mcp_user_id(), dish_id, quantity)


@mcp_server.tool()
async def view_cart() -> dict:
    """View the authenticated user's cart."""
    async with AsyncSessionLocal() as db:
        return (await view_user_cart(db, require_mcp_user_id())).model_dump(mode="json")


@mcp_server.tool()
async def preview_order() -> dict:
    """Create a five-minute order confirmation preview."""
    async with AsyncSessionLocal() as db:
        return (await preview_user_order(db, require_mcp_user_id())).model_dump(mode="json")


@mcp_server.tool()
async def place_order(confirmation_id: str) -> dict:
    """Place an order only with a valid, unexpired preview confirmation ID."""
    async with AsyncSessionLocal() as db:
        result = await place_user_order(
            db, require_mcp_user_id(),
            PlaceOrderRequest(confirmation_id=UUID(confirmation_id)),
        )
        return result.model_dump(mode="json")


@mcp_server.tool()
async def track_order(order_id: str) -> dict:
    """Track an order owned by the authenticated user."""
    async with AsyncSessionLocal() as db:
        result = await track_user_order(db, require_mcp_user_id(), UUID(order_id))
        return result.model_dump(mode="json")


@mcp_server.tool()
async def cancel_order(order_id: str, reason: str | None = None) -> dict:
    """Cancel an eligible order owned by the authenticated user."""
    async with AsyncSessionLocal() as db:
        result = await cancel_user_order(
            db, require_mcp_user_id(), UUID(order_id), CancelOrderRequest(reason=reason)
        )
        return result.model_dump(mode="json")
