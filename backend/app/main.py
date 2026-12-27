import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from app.modules.auth.router import router as auth_router
from app.modules.evaluation.router import router as evaluation_router
from app.modules.restaurants.router import router as restaurants_router
from app.mcp_server.server import MCPAuthMiddleware, mcp_server
from app.modules.dishes.router import router as dishes_router
from app.modules.cart.router import router as cart_router
from app.modules.confirmation.router import router as confirmation_router
from app.modules.orders.router import router as orders_router
from app.modules.users.router import router as profile_router
from app.modules.genie.router import router as genie_router
from app.modules.group_orders.router import router as group_orders_router

from app.core.config import settings
from app.db.database import AsyncSessionLocal, get_db
from app.simulator.order_simulator import run_simulator


app = FastAPI(
    title=settings.APP_NAME,
    description="AI-powered food ordering platform with MCP integration.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://192.168.1.103:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register application routers
app.include_router(auth_router)
app.include_router(evaluation_router)
app.include_router(restaurants_router)

app.include_router(dishes_router)
app.include_router(cart_router)
app.include_router(confirmation_router)
app.include_router(orders_router)
app.include_router(profile_router)
app.include_router(genie_router)
app.include_router(group_orders_router)

@app.get("/health", tags=["Health"])
async def health_check():
    return {
        "status": "healthy",
        "service": settings.APP_NAME,
        "version": app.version,
    }


@app.get("/health/db", tags=["Health"])
async def database_health_check(
    db: AsyncSession = Depends(get_db)
):
    try:
        await db.execute(text("SELECT 1"))

        return {
            "status": "healthy",
            "database": "connected",
        }

    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database connection failed",
        ) from exc


mcp_http_app = mcp_server.streamable_http_app(
    streamable_http_path="/mcp",
    stateless_http=True,
)
mcp_http_app.add_middleware(MCPAuthMiddleware)
app.mount("/", mcp_http_app)


@asynccontextmanager
async def application_lifespan(_app):
    session_manager = mcp_server._lowlevel_server._session_manager
    async with session_manager.run():
        step = settings.ORDER_SIMULATOR_STEP_SECONDS
        worker = asyncio.create_task(run_simulator(AsyncSessionLocal, step)) if step else None
        try:
            yield
        finally:
            if worker:
                worker.cancel()
                with suppress(asyncio.CancelledError):
                    await worker


app.router.lifespan_context = application_lifespan
