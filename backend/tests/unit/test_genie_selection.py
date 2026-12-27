from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from app.modules.confirmation.schemas import OrderPreviewResponse
from app.modules.genie import router
from app.modules.genie.ai import GenieAction
from app.modules.genie.schemas import GenieAgentRequest, GenieRecommendationInput
from app.modules.genie.selection import resolve_choice, selection_action


CARDS = [
    GenieRecommendationInput(id="D1", name="Mysore Masala Dosa (Large)", restaurant_name="Desi Kitchen 74", rating=4.6, price=272),
    GenieRecommendationInput(id="D2", name="Mysore Masala Dosa", restaurant_name="Dosa Express 2", rating=3.7, price=272),
    GenieRecommendationInput(id="D3", name="Masala Dosa (Large)", restaurant_name="Dosa Junction 98", rating=3.7, price=231),
]


class SelectionTests(TestCase):
    def test_missing_tool_arguments_and_local_fallback(self):
        for prompt, expected, quantity in [
            ("order first one with 4.6 rating please", "D1", 1),
            ("please give me the 4.6-rated one", "D1", 1),
            ("order the cheapest one", "D3", 1),
            ("get me two of the third one", "D3", 2),
            ("add option #2", "D2", 1),
            ("order from Dosa Express 2", "D2", 1),
            ("pehla wala order kar do", "D1", 1),
        ]:
            for initial in [GenieAction(action="add_to_cart", provider="groq"), GenieAction(action="search")]:
                with self.subTest(prompt=prompt, provider=initial.provider):
                    action = selection_action(prompt, initial, False, CARDS)
                    self.assertEqual(action.action, "add_to_cart")
                    dish, _ = resolve_choice(prompt, action, CARDS)
                    self.assertEqual(dish.id, expected)
                    self.assertEqual(action.quantity or 1, quantity)

    def test_no_guess_on_tie_missing_option_or_conflict(self):
        for prompt in ["order the 3.7 rated one", "order first rated 3.7", "add #9", "order the 4.5 rated one"]:
            with self.subTest(prompt=prompt):
                action = selection_action(prompt, GenieAction(action="add_to_cart", selection="first"), False, CARDS)
                dish, question = resolve_choice(prompt, action, CARDS)
                self.assertIsNone(dish)
                self.assertIn("?", question)

    def test_question_does_not_add(self):
        action = selection_action("which one is cheapest?", GenieAction(action="search"), False, CARDS)
        self.assertEqual(action.action, "search")


class ChatCheckoutTests(IsolatedAsyncioTestCase):
    async def test_ambiguous_choice_then_preview_and_confirm(self):
        user = SimpleNamespace(id=uuid4())
        db = AsyncMock()
        db.get.return_value = SimpleNamespace(city="Mumbai", address="Home", name="Dosa Express 2")
        preview = OrderPreviewResponse(
            confirmation_id=uuid4(), cart_id=uuid4(), restaurant_id="R2",
            items=[dict(dish_id="D2", dish_name=CARDS[1].name, quantity=2, unit_price=272, line_total=544)],
            subtotal=544, tax_amount=27, delivery_fee=30, total_amount=601,
            requires_second_confirmation=False, expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        )
        with (
            patch.object(router, "interpret_action", return_value=GenieAction(action="add_to_cart", provider="groq")),
            patch.object(router, "_current_cards", return_value=CARDS),
            patch.object(router, "add_to_cart_tool") as add,
            patch.object(router, "preview_user_order", return_value=preview),
            patch.object(router, "place_user_order", return_value=SimpleNamespace(id=uuid4(), eta_minutes=25)) as place,
        ):
            async def ask(prompt, state):
                return await router.genie_agent(GenieAgentRequest(prompt=prompt, recommendations=CARDS, state=state), user, db)

            question = await ask("order two of the 3.7 rated ones", {})
            self.assertEqual(question.action, "clarify")
            add.assert_not_awaited()
            bill = await ask("2", question.state)
            self.assertEqual(bill.preview.total_amount, 601)
            self.assertTrue(bill.cart_updated)
            self.assertEqual(bill.state["confirmation_id"], str(preview.confirmation_id))
            reviewed = await ask("please order it", bill.state)
            add.assert_awaited_once_with(db, user.id, "D2", 2, commit=False, max_total=None)
            place.assert_not_awaited()
            result = await ask("yes", reviewed.state)
            self.assertTrue(result.placed_order_id)
            self.assertEqual(place.await_args.args[2].confirmation_id, preview.confirmation_id)

