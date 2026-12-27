# MCP setup

Twiggy exposes a Streamable HTTP MCP endpoint at /mcp. The endpoint uses the
same bearer token as the commerce API and applies ownership checks on every
tool call.

For local development, start the backend on port 8000. For a deployed service,
replace the base URL with the Render service URL.

1. Create a short-lived evaluation identity:

~~~powershell
$api = "http://localhost:8000"
$body = '{"diet":"veg","allergens":["peanut"],"city":"Mumbai","budget":500}'
$session = Invoke-RestMethod -Method Post -Uri "$api/api/eval/token" -ContentType "application/json" -Body $body
$token = $session.token
~~~

2. Open MCP Inspector and add a Streamable HTTP server:

~~~text
http://localhost:8000/mcp
~~~

3. Set the authorization header to:

~~~text
Bearer <token>
~~~

4. Call tools/list, then test search_restaurants, get_menu, add_to_cart,
view_cart and preview_order.

The safe checkout sequence is:

~~~text
preview_order
show the returned items, fees, total and expiry to the user
wait for an explicit yes
confirm_high_value_order when the total exceeds ₹2,000
wait for a second explicit yes when required
place_order with the confirmation ID
track_order or cancel_order with the returned order ID
~~~

place_order rejects missing, expired, used, cross-user or cart-version
mismatched confirmation IDs. The server also rechecks restaurant availability,
diet, allergens, delivery details, ETA and payable total at placement.

The direct check is reproducible from the repository root:

~~~powershell
.\backend\.venv\Scripts\python.exe evals\mcp_eval.py --api http://localhost:8000
~~~
