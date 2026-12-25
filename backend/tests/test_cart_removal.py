from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace
from uuid import uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.modules.cart.models import Cart, CartItem
from app.modules.cart.router import get_current_app_user, get_db, router
from app.modules.users.models import User


class CartRemovalTest(IsolatedAsyncioTestCase):
    async def test_delete_response_matches_persisted_cart(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        # Only the projected dish columns are needed. SQLite lacks Postgres arrays.
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE dishes (id TEXT PRIMARY KEY, restaurant_id TEXT, "
                "name TEXT, veg_type TEXT, jain_friendly BOOLEAN, spice_level INT, "
                "allergens TEXT, price INT, prep_minutes INT, rating FLOAT)"
            )
            connection.exec_driver_sql(
                "INSERT INTO dishes (id, name, price, veg_type, allergens, restaurant_id) VALUES "
                "('D0001', 'Dosa', 343, 'veg', '', 'R001'), ('D0002', 'Idli', 343, 'veg', '', 'R001')"
            )
            Cart.__table__.create(connection)
            CartItem.__table__.create(connection)

        user = User(id=uuid4())
        with Session(engine) as session:
            session.add(Cart(user_id=user.id, restaurant_id="R001", items=[
                CartItem(dish_id="D0001", quantity=1),
                CartItem(dish_id="D0002", quantity=1),
            ]))
            session.commit()

        async def database():
            with Session(engine, expire_on_commit=False) as session:
                db = AsyncMock()
                db.execute.side_effect = session.execute
                db.commit.side_effect = session.commit
                db.delete.side_effect = session.delete
                yield db

        async def current_user():
            return user

        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_db] = database
        app.dependency_overrides[get_current_app_user] = current_user
        reads = []

        @event.listens_for(engine, "before_cursor_execute")
        def count_reads(conn, cursor, statement, parameters, context, executemany):
            if statement.startswith("SELECT"):
                reads.append(statement)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            self.assertEqual((await client.get("/api/cart")).json()["subtotal"], 686)
            self.assertEqual(len(reads), 1)
            profile = SimpleNamespace(diet="veg", allergens=[], budget=1500)
            with patch("app.modules.cart.service.get_user_profile", return_value=profile):
                for quantity in (2, 1):
                    reads.clear()
                    response = await client.patch("/api/cart/items/D0001", json={"quantity": quantity})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(len(reads), 1)  # Profile and authentication are stubbed.
                    cart = response.json()
                    self.assertEqual(cart, (await client.get("/api/cart")).json())
                    self.assertEqual(cart["item_count"], quantity + 1)
                    self.assertEqual(cart["subtotal"], 343 * (quantity + 1))
            for dish, count in [("D0001", 1), ("D0001", 1), ("D0002", 0)]:
                response = await client.delete(f"/api/cart/items/{dish}")
                self.assertEqual(response.status_code, 200)
                cart = response.json()
                self.assertEqual(cart, (await client.get("/api/cart")).json())
                self.assertEqual(cart["item_count"], count)
                self.assertEqual(cart["subtotal"], 343 * count)
                self.assertEqual(cart["restaurant_id"], "R001" if count else None)
                self.assertEqual([line["dish_id"] for line in cart["items"]], ["D0002"] * count)

            with patch("app.modules.cart.service.get_user_profile", return_value=profile):
                response = await client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 2})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["subtotal"], 686)
                self.assertEqual(response.json(), (await client.get("/api/cart")).json())
