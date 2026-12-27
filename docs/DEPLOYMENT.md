# Twiggy deployment

This repository is prepared for a free-tier demonstration deployment with
Supabase, Render and Vercel.

~~~text
Supabase PostgreSQL + Auth
             │
             ▼
Render: FastAPI, REST API, Genie, MCP /mcp, order simulator
             │
             ▼
Vercel: Next.js web app
~~~

The application does not send database credentials or model keys to the
browser. The frontend receives only the public API URL. Genie runs in the
FastAPI service and uses the same commerce services as external MCP clients.

## 1. Create the Supabase project

Create a project at https://supabase.com. From Project Settings, record the
project URL, the publishable key and the PostgreSQL connection values. Use the
session pooler values when the host does not support a direct IPv6 connection.

The Render backend needs:

~~~text
SUPABASE_URL=https://<project-ref>.supabase.co
SUPABASE_PUBLISHABLE_KEY=<publishable-key>
DB_HOST=<pooler-host>
DB_PORT=5432
DB_NAME=postgres
DB_USER=postgres.<project-ref>
DB_PASSWORD=<database-password>
~~~

## 2. Deploy the backend to Render

1. Push the repository to GitHub.
2. In Render, choose New → Blueprint and select the repository.
3. Render reads render.yaml and builds backend/Dockerfile from the repository
   root.
4. Fill in every variable marked sync: false.
5. Set CORS_ORIGINS temporarily to http://localhost:3000. Replace it with the
   Vercel URL in step 3.
6. Add at least one model provider key. OpenRouter, Groq or Gemini can be
   used. Local parsing still handles deterministic fallback cases.

The container runs alembic upgrade head before starting Uvicorn. After the
first successful deploy, open the Render shell and seed the catalogue:

~~~bash
python scripts/seed.py --apply
~~~

The image contains the supplied data/twiggy_genie_v1 catalogue. Seeding is
idempotent and validates the 120 restaurants and 3,000 dishes before commit.

Copy the Render service URL, for example
https://twiggy-genie-api.onrender.com. Verify:

~~~text
GET https://<render-service>/health
GET https://<render-service>/health/db
~~~

Render's free web service can sleep when idle. The first request after idle
may take longer, and an SSE connection can be interrupted by a platform
restart. Use a paid always-on service for a production SLA.

## 3. Deploy the frontend to Vercel

1. In Vercel, import the same GitHub repository.
2. Set Root Directory to frontend.
3. Set NEXT_PUBLIC_API_URL to the Render URL, without a trailing slash.
4. Build with the existing Next.js settings.

After deployment, add the Vercel URL to Render's CORS_ORIGINS, separated by
commas if local development should remain enabled:

~~~text
https://<project>.vercel.app,http://localhost:3000
~~~

Redeploy the Render service after changing CORS.

## 4. Verify the deployed system

Create a fresh evaluation user:

~~~powershell
$api = "https://<render-service>"
$body = '{"diet":"veg","allergens":["peanut"],"city":"Mumbai","budget":500}'
$session = Invoke-RestMethod -Method Post -Uri "$api/api/eval/token" -ContentType "application/json" -Body $body
$token = $session.token
~~~

Run the direct MCP evaluation against the deployed API:

~~~powershell
.\backend\.venv\Scripts\python.exe evals\mcp_eval.py --api $api
~~~

The expected result is 16 passed checks and zero failures. The evaluation
creates isolated users, carts and orders, so use a non-production database.

For MCP Inspector, choose Streamable HTTP and enter:

~~~text
https://<render-service>/mcp
~~~

Set the authorization header to:

~~~text
Bearer <token>
~~~

Then verify tools/list, search_restaurants, get_menu, add_to_cart, view_cart,
preview_order, place_order, track_order and cancel_order.

Finally, open the Vercel site and test this flow:

~~~text
order something spicy under ₹300 that arrives in 30 minutes,
no peanuts, I am vegetarian
~~~

Select a result, confirm the order preview with yes, and watch the order move
through the simulator. ORDER_SIMULATOR_STEP_SECONDS=30 means one lifecycle
stage takes about 30 seconds.

## Environment checklist

| Service | Required values |
| --- | --- |
| Supabase | Project URL, publishable key, database password |
| Render | Database values, Supabase values, CORS_ORIGINS, at least one model key |
| Vercel | NEXT_PUBLIC_API_URL |

Never commit .env, database passwords, Supabase secrets or model keys.
backend/.env.example contains names only.
