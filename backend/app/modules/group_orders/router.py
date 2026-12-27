from collections import Counter
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import token_urlsafe
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_app_user
from app.db.database import get_db
from app.guardrails.allergens import has_allergen_conflict
from app.guardrails.diet import is_diet_compatible
from app.modules.cart.models import Cart
from app.modules.cart.repository import get_or_create_cart
from app.modules.cart.service import merge_cart_dish
from app.guardrails.budget import check_cart_budget
from app.modules.dishes.repository import find_restaurant_menu
from app.modules.group_orders.models import GroupOrder
from app.modules.restaurants.models import Restaurant
from app.modules.users.models import Profile


router = APIRouter(prefix="/api/group-orders", tags=["Group orders"])


class Start(BaseModel):
    restaurant_id: str = Field(min_length=1, max_length=10)


class Invite(BaseModel):
    token: SecretStr = Field(min_length=43, max_length=43)


class Edit(Invite):
    dish_id: str = Field(min_length=1, max_length=10)
    quantity: int = Field(ge=0, le=20)


class Finish(Invite):
    version: int = Field(ge=1)


def digest(token: str) -> str:
    return sha256(token.encode()).hexdigest()


async def lookup(db, invite, *, lock=False):
    query = select(GroupOrder).where(
        GroupOrder.invite_hash == digest(invite.token.get_secret_value())
    )
    group = await db.scalar(query.with_for_update() if lock else query)
    if not group or group.expires_at <= datetime.now(timezone.utc):
        raise HTTPException(410, "This invite is invalid, expired or closed.")
    return group


def compatible(dish, profile):
    return (
        profile is not None
        and is_diet_compatible(dish.veg_type, dish.jain_friendly, profile.diet)
        and not has_allergen_conflict(dish.allergens, profile.allergens)
    )


@router.post("/start")
async def start(payload: Start, user=Depends(get_current_app_user), db: AsyncSession = Depends(get_db)):
    restaurant = await db.get(Restaurant, payload.restaurant_id)
    if not restaurant or not restaurant.is_open:
        raise HTTPException(409, "Choose an open restaurant.")
    now = datetime.now(timezone.utc)
    await db.execute(delete(GroupOrder).where(GroupOrder.expires_at <= now))
    token = token_urlsafe(32)
    db.add(GroupOrder(invite_hash=digest(token), host_id=user.id,
                      restaurant_id=restaurant.id, expires_at=now + timedelta(hours=2)))
    await db.commit()
    return {"token": token}


async def snapshot(db, group, viewer):
    restaurant, dishes = await find_restaurant_menu(db, group.restaurant_id)
    host = await db.get(Profile, group.host_id)
    guest = await db.get(Profile, viewer)
    totals = Counter()
    for picks in group.picks.values():
        totals.update(picks)
    mine = group.picks.get(str(viewer), {})
    return {
        "host": viewer == group.host_id,
        "restaurant": restaurant.name,
        "version": group.version,
        "expires_at": group.expires_at,
        "contributors": len(group.picks),
        "items": [
            {"id": d.id, "name": d.name, "price": d.price, "veg_type": d.veg_type,
             "allergens": d.allergens, "mine": mine.get(d.id, 0), "quantity": totals[d.id],
             "available": restaurant.is_open and compatible(d, host) and compatible(d, guest)}
            for d in dishes
        ],
    }


@router.post("/view")
async def view(payload: Invite, user=Depends(get_current_app_user), db: AsyncSession = Depends(get_db)):
    return await snapshot(db, await lookup(db, payload), user.id)


@router.post("/edit")
async def edit(payload: Edit, user=Depends(get_current_app_user), db: AsyncSession = Depends(get_db)):
    group = await lookup(db, payload, lock=True)
    key = str(user.id)
    mine = dict(group.picks.get(key, {}))
    if payload.quantity:
        restaurant, dishes = await find_restaurant_menu(db, group.restaurant_id)
        dish = next((d for d in dishes if d.id == payload.dish_id), None)
        if not restaurant.is_open or not dish:
            raise HTTPException(409, "This dish is unavailable.")
        for person in {group.host_id, user.id}:
            if not compatible(dish, await db.get(Profile, person)):
                raise HTTPException(409, "This dish conflicts with group preferences.")
        mine[payload.dish_id] = payload.quantity
    else:
        mine.pop(payload.dish_id, None)
    updated = dict(group.picks)
    if mine:
        updated[key] = mine
    else:
        updated.pop(key, None)
    if sum(p.get(payload.dish_id, 0) for p in updated.values()) > 20:
        raise HTTPException(409, "This group already reached the limit of 20 for this dish.")
    group.picks = updated
    group.version += 1
    result = await snapshot(db, group, user.id)
    await db.commit()
    return result


@router.post("/close")
async def close(payload: Invite, user=Depends(get_current_app_user), db: AsyncSession = Depends(get_db)):
    group = await lookup(db, payload, lock=True)
    if user.id != group.host_id:
        raise HTTPException(403, "Only the host can close this group.")
    await db.delete(group)
    await db.commit()
    return {"closed": True}


@router.post("/finish")
async def finish(payload: Finish, user=Depends(get_current_app_user), db: AsyncSession = Depends(get_db)):
    """Lock the reviewed draft and transfer it once. The host still has to check out."""
    group = await lookup(db, payload, lock=True)
    if user.id != group.host_id:
        raise HTTPException(403, "Only the host can check out.")
    if payload.version != group.version or not group.picks:
        raise HTTPException(409, "The group changed. Review the latest items first.")
    restaurant, dishes = await find_restaurant_menu(db, group.restaurant_id)
    if not restaurant.is_open:
        raise HTTPException(409, "The restaurant is closed.")
    menu = {dish.id: dish for dish in dishes}
    host = await db.get(Profile, user.id)
    totals = Counter()
    for person, picks in group.picks.items():
        profile = await db.get(Profile, UUID(person))
        for dish_id, count in picks.items():
            dish = menu.get(dish_id)
            if not dish or not compatible(dish, host) or not compatible(dish, profile):
                raise HTTPException(409, "A group item is no longer eligible. Review your group.")
            totals[dish_id] += count

    await db.scalar(select(Cart.id).where(Cart.user_id == user.id).with_for_update())
    cart = await get_or_create_cart(db, user.id)
    for dish_id, count in totals.items():
        current = next((line.quantity for line in cart.items if line.dish_id == dish_id), 0)
        if current + count > 20:
            raise HTTPException(409, "Reduce the quantity to at most 20 per dish including your cart.")
        merge_cart_dish(cart, menu[dish_id], count)
    check_cart_budget(cart)
    await db.delete(group)
    await db.commit()
    return {"ready": True}
