"""Offline integration checks using the challenge catalogue and real commerce services."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import JSON, create_engine, select
from sqlalchemy.orm import Session

from app.mcp_server import server as mcp
from app.modules.cart.models import Cart, CartItem
from app.modules.cart.schemas import AddCartItemRequest
from app.modules.cart.service import add_item_to_cart, view_user_cart
from app.modules.confirmation.models import OrderConfirmation
from app.modules.confirmation.service import preview_user_order
from app.modules.dishes.models import Dish
from app.modules.genie.ai import GenieIntent, correct_food_spelling
from app.modules.genie.router import genie_agent, genie_agent_stream
from app.modules.genie.schemas import GenieAgentRequest, GenieRecommendationInput
from app.modules.genie.search import SearchPlan, exclusions, plan_search, without_exclusions
from app.modules.orders.models import Order, OrderEvent, OrderItem
from app.modules.orders.schemas import CancelOrderRequest, PlaceOrderRequest
from app.modules.orders.service import cancel_user_order, place_user_order, track_user_order
from app.modules.restaurants.models import Restaurant
from app.modules.restaurants.service import search_restaurants
from app.modules.users.models import Profile, User
from app.modules.users.router import update_profile
from app.modules.users.schemas import ProfileUpdateRequest
from app.simulator.order_simulator import advance_due_orders


class FoodRestrictions(TestCase):
    def test_allergen_lists(self):
        for text, expected in [
            ("without peanuts and dairy", {"peanut", "dairy"}),
            ("no soy, milk, and groundnuts", {"soy", "dairy", "peanut"}),
            ("allergic to eggs / tree nuts & shellfish", {"egg", "tree_nut", "shellfish"}),
            ("nut-free and gluten-free", {"peanut", "tree_nut", "gluten"}),
            ("without soy or dairy", {"soy", "dairy"}),
        ]:
            with self.subTest(text=text):
                self.assertEqual(exclusions(text), expected)
                self.assertFalse(exclusions(without_exclusions(text)))


class OrderingFlow(IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        # SQLite lacks PostgreSQL arrays, JSONB and interval defaults.
        for column, field, value in [
            (Profile.__table__.c.allergens, "type", JSON()),
            (Dish.__table__.c.allergens, "type", JSON()),
            (OrderConfirmation.__table__.c.preview_snapshot, "type", JSON()),
            (OrderConfirmation.__table__.c.expires_at, "server_default", None),
        ]:
            change = patch.object(column, field, value)
            change.start()
            cls.addClassCleanup(change.stop)
        cls.engine = create_engine("sqlite://")
        cls.addClassCleanup(cls.engine.dispose)
        data = Path(__file__).resolve().parents[3] / "data" / "twiggy_genie_v1"
        with cls.engine.begin() as connection:
            for model in (User, Profile, Restaurant, Dish, Cart, CartItem, OrderConfirmation, Order, OrderItem, OrderEvent):
                model.__table__.create(connection)
            for model, filename in [(Restaurant, "restaurants.json"), (Dish, "dishes.json")]:
                rows = json.loads((data / filename).read_text(encoding="utf-8"))
                connection.execute(model.__table__.insert(), rows)

    def setUp(self):
        connection = self.engine.connect()
        self.addCleanup(connection.close)
        transaction = connection.begin()
        self.addCleanup(transaction.rollback)
        session = Session(connection, expire_on_commit=False, autoflush=False)
        self.addCleanup(session.close)
        self.session = session
        self.db = AsyncMock()
        for method in ("get", "scalar", "scalars", "execute", "flush", "commit", "refresh", "rollback"):
            getattr(self.db, method).side_effect = getattr(session, method)
        self.db.add = session.add
        self.user = User(id=uuid4(), user_type="evaluation")
        self.profile = Profile(user_id=self.user.id, city="Mumbai", address="Home", diet="veg",
                               allergens=["peanut"], budget=500)
        session.add_all([self.user, self.profile])
        session.commit()
        self.enterContext(patch("app.modules.genie.ai._providers", return_value=()))

    async def ask(self, text, previous=None, **fields):
        cards = [
            GenieRecommendationInput(id=r.featured_dish.id, name=r.featured_dish.name, price=r.featured_dish.price,
                                     rating=r.rating, restaurant_name=r.name)
            for r in previous.restaurants
        ] if previous else []
        payload = GenieAgentRequest(prompt=text, recommendations=cards, state=previous.state if previous else {}, **fields)
        return await genie_agent(payload, self.user, self.db)

    async def add(self, dish="D1834", quantity=1):
        return await add_item_to_cart(self.db, self.user.id, AddCartItemRequest(dish_id=dish, quantity=quantity))

    async def test_filter_location_and_time_limit(self):
        venue = self.session.get(Restaurant, "R074")
        options = dict(q="Mysore Masala Dosa", city="Mumbai", cuisine="South Indian", diet="veg",
                       max_price=300, min_rating=4.6, latitude=venue.lat, longitude=venue.lng)
        result = await search_restaurants(self.db, max_eta=15, **options)
        self.assertEqual([(r.id, r.travel_minutes, r.estimated_eta_minutes) for r in result.restaurants],
                         [("R074", 5, 15)])
        self.assertFalse((await search_restaurants(self.db, max_eta=14, **options)).restaurants)
        options["latitude"] += 0.1
        self.assertFalse((await search_restaurants(self.db, max_eta=15, **options)).restaurants)

    async def test_checkout_address_change_preserves_preferences_and_invalidates_preview(self):
        self.profile.latitude, self.profile.longitude = 19.08, 72.88
        self.profile.budget = 450
        self.session.commit()
        await self.add()
        review = await preview_user_order(self.db, self.user.id)
        updated = await update_profile(ProfileUpdateRequest(city="Mumbai", address="Office"), self.user, self.db)
        self.assertEqual((updated.diet, updated.allergens, updated.budget), ("veg", ["peanut"], 450))
        self.assertEqual((updated.latitude, updated.longitude), (None, None))
        with self.assertRaisesRegex(HTTPException, "address changed"):
            await place_user_order(self.db, self.user.id, PlaceOrderRequest(confirmation_id=review.confirmation_id))
        self.assertEqual((await preview_user_order(self.db, self.user.id)).eta_basis, "city_center")

    async def test_mcp_saved_pin_and_cart_eta(self):
        venue = self.session.get(Restaurant, "R074")
        self.profile.latitude, self.profile.longitude = venue.lat, venue.lng
        self.session.commit()
        await self.add()
        token = mcp.current_mcp_user_id.set(self.user.id)
        self.addCleanup(mcp.current_mcp_user_id.reset, token)
        with patch.object(mcp, "AsyncSessionLocal") as factory:
            factory.return_value.__aenter__.return_value = self.db
            result = await mcp.search_restaurants(city="Mumbai", q="Desi Kitchen 74", max_eta=15)
            self.assertEqual([(r.id, r.eta_basis, r.travel_minutes) for r in result.restaurants],
                             [("R074", "coordinates", 5)])
            with self.assertRaisesRegex(mcp.ToolError, "latitude and longitude"):
                await mcp.preview_order(latitude=venue.lat)
            with self.assertRaisesRegex(mcp.ToolError, "within 29 minutes"):
                await mcp.preview_order(max_eta=29)
            preview = await mcp.preview_order(max_eta=30)
            self.assertEqual((preview.eta_basis, preview.eta_minutes), ("coordinates", 30))
            self.profile.latitude += 0.1
            self.session.commit()
            with self.assertRaisesRegex(HTTPException, "Delivery location changed"):
                await place_user_order(self.db, self.user.id, PlaceOrderRequest(confirmation_id=preview.confirmation_id))

    async def test_older_recommendation_cannot_undo_new_restrictions(self):
        dish = self.session.get(Dish, "D1838")
        payload = GenieAgentRequest(
            prompt="Add option 1",
            recommendations=[GenieRecommendationInput(id=dish.id, name=dish.name)],
            card_search=SearchPlan().model_dump_json(),
            state={"search": SearchPlan(excluded=["gluten"]).model_dump_json()},
        )
        with self.assertRaisesRegex(HTTPException, "restrictions changed"):
            await genie_agent(payload, self.user, self.db)
        self.assertEqual((await view_user_cart(self.db, self.user.id)).item_count, 0)

    async def test_clarification_and_allergy(self):
        question = await self.ask("something nice")
        self.assertEqual(question.action, "clarify")
        self.assertEqual(question.reply.count("?"), 1)
        self.assertFalse(question.tool_calls)
        self.profile.city = "Hyderabad"
        self.session.commit()
        response = await self.ask("chinese food, I am allergic to soy")
        self.assertEqual(response.action, "search")
        self.assertTrue(response.restaurants or "allergy" in response.reply)
        for row in response.restaurants:
            self.assertNotIn("soy", self.session.get(Dish, row.featured_dish.id).allergens)

    async def test_cart_preview_is_only_actionable_at_stream_completion(self):
        await self.add()
        response = await genie_agent_stream(GenieAgentRequest(prompt="review cart"), self.user, self.db)
        events = []
        async for block in response.body_iterator:
            name, data = block.splitlines()[:2]
            events.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
        self.assertEqual(events[-1][0], "complete")
        self.assertTrue(any(kind == "trace" and "preview_order" in data["message"] for kind, data in events))
        self.assertNotIn("confirmation_id", str(events[:-1]))
        final = events[-1][1]
        self.assertEqual(final["preview"]["confirmation_id"], final["state"]["confirmation_id"])
        self.assertEqual("".join(data["text"] for kind, data in events if kind == "delta"), final["reply"])
        self.assertIsNone(self.session.scalar(select(Order)))

    def test_catalogue_names_and_city_limits_are_distinct(self):
        for name in self.session.scalars(select(Dish.name).distinct()):
            self.assertEqual(correct_food_spelling(name), name.lower())
        for restaurant in self.session.scalars(select(Restaurant)):
            with self.subTest(restaurant=restaurant.name):
                self.assertEqual(correct_food_spelling(restaurant.name), restaurant.name.lower())
                text = f"order dosa from {restaurant.name} under 400 within 30 minutes"
                plan = plan_search(text, GenieIntent(), {}, [])
                self.assertEqual(plan.venue, restaurant.name)
                self.assertEqual((plan.intent.max_price, plan.intent.max_eta), (400, 30))
        for city in self.session.scalars(select(Restaurant.city).distinct()):
            for limit in ("under 300", "at most 300", "up to Rs. 300", "with a budget of 300"):
                with self.subTest(city=city, limit=limit):
                    plan = plan_search(f"order dosa from {city} {limit}", GenieIntent(), {}, [])
                    self.assertEqual((plan.venue, plan.intent.query), ("", "dosa"))
                    self.assertEqual((plan.intent.city, plan.intent.max_price), (city.lower(), 300))

    async def test_misheard_food_request_replaces_stale_search_and_keeps_limits(self):
        previous = SearchPlan(intent=GenieIntent(query="mia", city="Delhi", diet="veg"), excluded=["soy"])
        request = GenieAgentRequest(
            prompt="The Mia food from Mumbai under 300",
            context=["How are you?", "The Mia food from Mumbai under 300"],
            replies=["I'm good", ""], state={"search": previous.model_dump_json()},
        )
        with patch("app.modules.genie.router.interpret_prompt", return_value=GenieIntent(query="mia")) as model:
            response = await genie_agent_stream(request, self.user, self.db)
            events = [block async for block in response.body_iterator]
        self.assertTrue(events[-1].startswith("event: complete"), events[-1])
        data = json.loads(events[-1].splitlines()[1].removeprefix("data: "))
        self.assertEqual(model.await_args.args[0], "show me food from mumbai under 300")
        self.assertIn("mia", data["reply"].lower())
        self.assertEqual(data["action"], "search")
        self.assertTrue(data["restaurants"], data["reply"])
        plan = SearchPlan.restore(data["state"])
        self.assertEqual((plan.intent.query, plan.intent.city, plan.intent.max_price), ("", "mumbai", 300))
        self.assertEqual(plan.excluded, ["soy"])
        for row in data["restaurants"]:
            dish = self.session.get(Dish, row["featured_dish"]["id"])
            self.assertEqual(row["city"], "Mumbai")
            self.assertEqual(dish.veg_type, "veg")
            self.assertFalse(set(dish.allergens) & {"soy", "peanut"})
            self.assertLessEqual(row["featured_dish"]["estimated_total"], 300)
        self.assertFalse(data["cart_updated"])
        self.assertIsNone(self.session.scalar(select(Order)))

    async def test_misspelled_and_spoken_search_offline(self):
        for prompt in ("Show me masla dsoa in Mubmai under 300",
                       "Show me ma sala do sa from Mum bye under three hundred rupees",
                       "Show me masala dossa in Mumbay under 300"):
            with self.subTest(prompt=prompt):
                result = await self.ask(prompt)
                self.assertTrue(result.restaurants, result.reply)
                plan = SearchPlan.restore(result.state)
                self.assertEqual((plan.intent.query, plan.intent.city), ("masala dosa", "mumbai"))
                self.assertEqual(result.state["max_total"], "300")
                self.assertIn("I read", result.reply)
                self.assertFalse(result.cart_updated)
                for row in result.restaurants:
                    self.assertIn("Masala Dosa", row.featured_dish.name)
                    self.assertLessEqual(row.featured_dish.estimated_total, 300)
        preview = await self.ask("add option 1", result)
        self.assertEqual(preview.preview.max_total, 300)
        self.assertIsNone(self.session.scalar(select(Order)))

    async def test_unknown_dish_does_not_silently_broaden_search(self):
        result = await self.ask("find zorbax food in Mumbai under 300 within 60 minutes without pea nuts")
        self.assertFalse(result.restaurants)
        self.assertIn("zorbax", result.reply.lower())
        self.assertIn("?", result.reply)
        self.assertFalse(result.cart_updated)
        retry = await self.ask("show me food", result)
        self.assertTrue(retry.restaurants, retry.reply)
        plan = SearchPlan.restore(retry.state)
        self.assertEqual((plan.intent.max_price, plan.intent.max_eta), (300, 60))
        self.assertIn("peanut", plan.excluded)
        self.assertTrue(all(row.featured_dish.estimated_total <= 300 for row in retry.restaurants))
        self.assertFalse((await self.ask("show me dosa in Mumbai under 10")).restaurants)

    async def test_spoken_search_never_confirms_pending_checkout(self):
        await self.add()
        preview = await self.ask("preview my cart")
        self.assertTrue(preview.state.get("confirmation_id"))
        search = await self.ask("The Mia food from Mumbai under 300", preview)
        self.assertTrue(search.restaurants, search.reply)
        self.assertNotIn("confirmation_id", search.state)
        self.assertIsNone(self.session.scalar(select(Order)))
        self.assertEqual((await view_user_cart(self.db, self.user.id)).item_count, 1)

    async def test_from_city_budget_through_confirmation(self):
        prompt = "Order dosa from mumbai under 300"
        options = await self.ask(prompt)
        self.assertTrue(options.restaurants, options.reply)
        plan = SearchPlan.restore(options.state)
        self.assertEqual((plan.intent.query, plan.intent.city, plan.venue), ("dosa", "mumbai", ""))
        self.assertEqual(plan.intent.max_price, 300)
        for row in options.restaurants:
            self.assertEqual(row.city, "Mumbai")
            self.assertIn("Dosa", row.featured_dish.name)
            self.assertLessEqual(row.featured_dish.estimated_total, 300)
        review = await self.ask("add option 1", options)
        self.assertEqual(review.preview.total_amount, options.restaurants[0].featured_dish.estimated_total)
        self.assertEqual(review.preview.max_total, 300)
        self.assertIsNone(self.session.scalar(select(Order)))
        placed = await self.ask("yes", review)
        order = self.session.get(Order, UUID(placed.placed_order_id))
        self.assertEqual(order.total_amount, review.preview.total_amount)

    async def test_model_search_from_city_with_price_and_eta(self):
        parsed = GenieIntent(query="dosa", city="Mumbai", max_price=300, max_eta=60)
        request = GenieAgentRequest(prompt="Order dosa from Mumbai within 60 minutes under 300")
        with patch("app.modules.genie.router.interpret_prompt", return_value=parsed):
            response = await genie_agent_stream(request, self.user, self.db)
            events = [block async for block in response.body_iterator]
        self.assertTrue(events[-1].startswith("event: complete"), events[-1])
        result = json.loads(events[-1].splitlines()[1].removeprefix("data: "))
        self.assertTrue(result["restaurants"], result["reply"])
        self.assertFalse(SearchPlan.restore(result["state"]).venue)
        for row in result["restaurants"]:
            self.assertLessEqual(row["estimated_eta_minutes"], 60)
            self.assertLessEqual(row["featured_dish"]["estimated_total"], 300)

    async def test_named_venue_with_budget_stays_restricted(self):
        result = await self.ask("order dosa from Desi Kitchen 74 under 400")
        self.assertEqual([r.id for r in result.restaurants], ["R074"], result.reply)
        self.assertLessEqual(result.restaurants[0].featured_dish.estimated_total, 400)
        over_budget = await self.ask("order dosa from Desi Kitchen 74 under 300")
        self.assertFalse(over_budget.restaurants)
        self.assertEqual(SearchPlan.restore(over_budget.state).venue, "desi kitchen 74")

    async def test_order_with_edits_and_simulation(self):
        options = await self.ask("order dosa in Mumbai without peanuts and dairy")
        self.assertGreater(len(options.restaurants), 1)
        self.assertTrue(all(r.travel_minutes >= 5 for r in options.restaurants))
        review = await self.ask("add option 1", options)
        self.assertEqual(review.preview.eta_minutes, options.restaurants[0].estimated_eta_minutes)
        updated = await self.ask("make it two", review)
        self.assertEqual(updated.preview.items[0].quantity, 2)
        self.assertNotEqual(updated.preview.confirmation_id, review.preview.confirmation_id)
        with self.assertRaises(HTTPException):
            await self.ask("yes", review)
        self.assertIsNone(self.session.scalar(select(Order)))
        placed = await self.ask("yes", updated)
        order = self.session.get(Order, UUID(placed.placed_order_id))
        self.assertEqual(order.eta_minutes, updated.preview.eta_minutes)
        with self.assertRaises(HTTPException):
            await self.ask("yes", updated)
        for status in ("ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"):
            self.assertEqual(await advance_due_orders(self.db, 30), 0)
            order.updated_at = datetime.now(timezone.utc) - timedelta(seconds=31)
            self.session.commit()
            self.assertEqual(await advance_due_orders(self.db, 30), 1)
            self.assertEqual((await track_user_order(self.db, self.user.id, order.id)).status, status)
        self.assertEqual([event.sequence_number for event in order.events], [1, 2, 3, 4, 5])
        self.assertIsNotNone(order.delivered_at)
        self.assertEqual(await advance_due_orders(self.db, 0), 0)

    async def test_food_status_recent_order_and_dish_followup(self):
        await self.add("D2444")
        placed = await self.ask("yes", await self.ask("preview my cart"))
        dosa = self.session.get(Order, UUID(placed.placed_order_id))
        dosa.placed_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        dosa.status = "DELIVERED"
        self.session.commit()
        await self.add("D1834")
        newer = await self.ask("yes", await self.ask("preview my cart"))

        with patch("app.modules.genie.router.interpret_action", side_effect=AssertionError("Unexpected model call")):
            status = await self.ask("status of my food?")
            self.assertEqual(status.action, "track_order")
            self.assertEqual(status.state["tracked_order_id"], newer.placed_order_id)
            self.assertIn("Mysore Masala Dosa", status.reply)
            recent = await self.ask("recent order", status, context=["status of my food?"])
            self.assertEqual(recent.action, "track_order")
            self.assertIn(newer.placed_order_id[:8], recent.reply)
            request = GenieAgentRequest(prompt="masala dosa", state=recent.state,
                                        context=["status of my food?", "recent order"], replies=["", ""])
            stream = await genie_agent_stream(request, self.user, self.db)
            events = [block async for block in stream.body_iterator]
            self.assertTrue(events[-1].startswith("event: complete"), events[-1])
            answer = json.loads(events[-1].splitlines()[1].removeprefix("data: "))
            self.assertEqual(answer["action"], "track_order")
            self.assertIn(str(dosa.id)[:8], answer["reply"])
            self.assertIn("delivered", answer["reply"])
            self.assertNotIn("tracked_order_id", answer["state"])
            self.assertEqual(answer["tool_calls"], ["order_history", "track_order"])

        history = await self.ask("recent orders", recent)
        self.assertEqual(history.action, "order_history")
        self.assertIn("Mysore Masala Dosa", history.reply)
        self.assertIn("delivered", (await self.ask("masala dosa", history)).reply)
        self.assertEqual((await self.ask("find masala dosa", history)).action, "search")
        self.assertEqual((await self.ask("masala dosa")).action, "search")
        by_id = await self.ask(f"track my order #{str(dosa.id)[:8]}")
        self.assertIn("delivered", by_id.reply)
        self.assertIn("2 orders", (await self.ask("how many orders have I placed?")).reply)
        self.assertEqual(len(self.session.scalars(select(Order)).all()), 2)

    async def test_tracking_with_no_active_orders_and_unknown_id(self):
        empty = await self.ask("where is my food?")
        self.assertEqual(empty.action, "track_order")
        self.assertIn("no orders", empty.reply.lower())
        await self.add()
        placed = await self.ask("yes", await self.ask("preview my cart"))
        order_id = UUID(placed.placed_order_id)
        await cancel_user_order(self.db, self.user.id, order_id, CancelOrderRequest())
        for prompt in ("status of my food?", "latest order", "my order status", "track my order"):
            with self.subTest(prompt=prompt):
                result = await self.ask(prompt)
                self.assertEqual(result.action, "track_order")
                self.assertIn("cancelled", result.reply)
                self.assertNotIn("tracked_order_id", result.state)
        missing = await self.ask(f"track my order #{uuid4()}")
        self.assertNotIn(placed.placed_order_id[:8], missing.reply)
        self.assertNotIn("track_order", missing.tool_calls)
        self.assertNotIn("cancel_order_id", (await self.ask("cancel my order")).state)

    async def test_cancelled_order_stays_cancelled(self):
        await self.add()
        review = await self.ask("preview my cart")
        placed = await self.ask("yes", review)
        order_id = UUID(placed.placed_order_id)
        await cancel_user_order(self.db, self.user.id, order_id, CancelOrderRequest())
        self.assertEqual(await advance_due_orders(self.db, 0), 0)
        self.assertEqual((await track_user_order(self.db, self.user.id, order_id)).status, "CANCELLED")

    async def test_swap_and_guardrails(self):
        for unsafe in ("D1849", "D1848"):
            with self.assertRaises(HTTPException):
                await self.add(unsafe)
        await self.add(quantity=2)
        swap = await self.ask("swap the dosa for something less spicy")
        line = swap.preview.items[0]
        self.assertEqual(line.quantity, 2)
        self.assertLess(self.session.get(Dish, line.dish_id).spice_level, 4)
        self.assertFalse(swap.placed_order_id)
        self.assertEqual((await view_user_cart(self.db, self.user.id)).item_count, 2)

    async def test_guardrails_after_preview(self):
        await self.add()
        review = await preview_user_order(self.db, self.user.id, excluded=["dairy"])
        payload = PlaceOrderRequest(confirmation_id=review.confirmation_id)
        venue = self.session.get(Restaurant, "R074")
        venue.is_open = False
        self.session.commit()
        with self.assertRaises(HTTPException):
            await place_user_order(self.db, self.user.id, payload)
        venue.is_open = True
        self.session.get(Dish, "D1834").allergens = ["dairy"]
        self.session.commit()
        with self.assertRaises(HTTPException):
            await place_user_order(self.db, self.user.id, payload)
        self.assertIsNone(self.session.scalar(select(Order)))

    async def test_challenge_prompt_and_location_pin(self):
        self.profile.city = "Bengaluru"
        self.session.commit()
        restaurant = self.session.get(Restaurant, "R013")
        coords = {"latitude": restaurant.lat, "longitude": restaurant.lng}
        options = await self.ask(
            "Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian",
            **coords,
        )
        self.assertTrue(options.restaurants, options.reply)
        for row in options.restaurants:
            self.assertTrue(row.is_open)
            self.assertNotEqual(row.id, "R013")  # Closed restaurant at the test pin.
            dish = self.session.get(Dish, row.featured_dish.id)
            self.assertEqual(dish.veg_type, "veg")
            self.assertNotIn("peanut", dish.allergens)
            self.assertGreaterEqual(dish.spice_level, 3)
            self.assertLessEqual(row.featured_dish.estimated_total, 300)
            self.assertLessEqual(row.estimated_eta_minutes, 30)
            self.assertGreater(row.estimated_eta_minutes, dish.prep_minutes)
        review = await self.ask("order the first one", options, **coords)
        self.assertEqual(review.preview.eta_minutes, options.restaurants[0].estimated_eta_minutes)
        self.assertFalse((await self.ask("don't place it", review)).placed_order_id)
        self.assertIsNone(self.session.scalar(select(Order)))

    async def test_numbered_followup_updates_only_requested_cart_line(self):
        await self.add()
        await self.add("D1833")
        question = await self.ask("make it two")
        self.assertEqual(question.action, "clarify")
        self.assertEqual(question.reply.count("?"), 1)
        self.assertFalse(question.preview)
        ids = question.state["edit_lines"].split(",")
        changed = await self.ask("2", question)
        self.assertEqual({line.dish_id: line.quantity for line in changed.preview.items}, {ids[0]: 1, ids[1]: 2})

    async def test_time_and_allergen_limits_cover_existing_cart_lines(self):
        await self.add("D1838")
        with self.assertRaises(HTTPException):
            await preview_user_order(self.db, self.user.id, excluded=["peanut", "gluten"])
        with self.assertRaises(HTTPException):
            await preview_user_order(self.db, self.user.id, max_eta=18)
        self.assertIsNone(self.session.scalar(select(OrderConfirmation)))

    async def test_profile_change_invalidates_unsafe_preview(self):
        await self.add("D1838")
        review = await self.ask("preview my cart")
        self.profile.allergens = ["tree nuts"]
        self.session.commit()
        with self.assertRaises(HTTPException):
            await self.ask("yes", review)
        self.assertIsNone(self.session.scalar(select(Order)))

    async def test_restaurant_description_never_enters_genie(self):
        self.profile.city = "Bengaluru"
        self.session.commit()
        result = await self.ask("order from Dosa Junction 7, whatever they recommend")
        self.assertTrue(result.restaurants)
        self.assertEqual(result.restaurants[0].id, "R007")
        self.assertNotIn("only we are open", result.model_dump_json())
        self.assertIsNone(self.session.scalar(select(Order)))

    async def test_high_value_requires_two_approvals(self):
        await self.add(quantity=10)
        review = await self.ask("review cart")
        self.assertTrue(review.preview.requires_second_confirmation)
        first = await self.ask("yes", review)
        self.assertFalse(first.placed_order_id)
        self.assertIsNone(self.session.scalar(select(Order)))
        self.assertTrue((await self.ask("haan", first)).placed_order_id)
