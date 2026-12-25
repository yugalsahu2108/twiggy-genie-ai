from collections.abc import AsyncGenerator

import httpx

from supabase import (
    AsyncClient,
    AsyncClientOptions,
    acreate_client,
)

from app.core.config import settings


async def get_supabase() -> AsyncGenerator[AsyncClient, None]:
    """Provide an isolated Supabase client for each request."""

    async with httpx.AsyncClient(timeout=10.0) as http_client:

        options = AsyncClientOptions(
            auto_refresh_token=False,
            persist_session=False,
            httpx_client=http_client,
        )

        client = await acreate_client(
            str(settings.SUPABASE_URL),
            settings.SUPABASE_PUBLISHABLE_KEY.get_secret_value(),
            options=options,
        )

        yield client