"""Central registry for all SQLAlchemy database models."""

from app.db.base import Base

from app.modules.users.models import User, Profile
from app.modules.evaluation.session import EvaluationSession
from app.modules.restaurants.models import Restaurant
from app.modules.dishes.models import Dish
from app.modules.cart.models import Cart, CartItem
from app.modules.group_orders.models import GroupOrder
from app.modules.confirmation.models import OrderConfirmation
from app.modules.orders.models import Order, OrderItem, OrderEvent


__all__ = [
    "Base",
    "User",
    "EvaluationSession",
    "Profile",
    "Restaurant",
    "Dish",
    "Cart",
    "CartItem",
    "GroupOrder",
    "OrderConfirmation",
    "Order",
    "OrderItem",
    "OrderEvent",
]
