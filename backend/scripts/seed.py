import argparse
import asyncio
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert


# --------------------------------------------------
# 1. Directory configuration
# --------------------------------------------------

BACKEND_DIR = Path(__file__).resolve().parents[1]

DATA_DIR = BACKEND_DIR.parent / "data" / "twiggy_genie_v1"


# --------------------------------------------------
# 2. Common validation configuration
# --------------------------------------------------

class SeedRecord(BaseModel):
    """Common validation rules for dataset records."""

    model_config = ConfigDict(
        strict=True,
        extra="forbid",
    )


# --------------------------------------------------
# 3. Restaurant validation schema
# --------------------------------------------------

class RestaurantSeed(SeedRecord):
    """Validate restaurant records before insertion."""

    id: str = Field(pattern=r"^R[0-9]{3}$")

    name: str = Field(min_length=1, max_length=150)

    city: str = Field(min_length=1, max_length=100)

    cuisine: str = Field(min_length=1, max_length=100)

    description: str = Field(min_length=1)

    lat: float = Field(ge=-90, le=90)

    lng: float = Field(ge=-180, le=180)

    rating: float = Field(ge=0, le=5)

    open_hours: str = Field(min_length=1, max_length=50)

    is_open: bool

    price_band: int = Field(ge=1, le=4)


# --------------------------------------------------
# 4. Dish validation schema
# --------------------------------------------------

class DishSeed(SeedRecord):
    """Validate dish records before insertion."""

    id: str = Field(pattern=r"^D[0-9]{4}$")

    restaurant_id: str = Field(pattern=r"^R[0-9]{3}$")

    name: str = Field(min_length=1, max_length=150)

    veg_type: Literal["veg", "egg", "nonveg"]

    jain_friendly: bool

    spice_level: int = Field(ge=0, le=5)

    allergens: list[
        Literal[
            "peanut",
            "tree_nut",
            "dairy",
            "egg",
            "gluten",
            "soy",
            "shellfish",
        ]
    ]

    price: int = Field(gt=0)

    prep_minutes: int = Field(gt=0, le=32767)

    rating: float = Field(ge=0, le=5)


# --------------------------------------------------
# 5. Load and validate JSON records
# --------------------------------------------------

def load_records(filename, schema):
    """Read and validate records from a JSON file."""

    with (DATA_DIR / filename).open(encoding="utf-8") as file:
        rows = json.load(file)

    if not isinstance(rows, list):
        raise ValueError(
            f"{filename} must contain a JSON array"
        )

    records = {}

    for row in rows:
        item = schema.model_validate(row)

        if item.id in records:
            raise ValueError(
                f"Duplicate ID in {filename}: {item.id}"
            )

        records[item.id] = item.model_dump()

    return records


# --------------------------------------------------
# 6. Validate dataset integrity
# --------------------------------------------------

def validate_dataset(restaurants, dishes):
    """Validate IDs, relationships and dietary integrity."""

    if set(restaurants) != {
        f"R{i:03d}" for i in range(1, 121)
    }:
        raise ValueError(
            "Expected restaurant IDs R001 through R120"
        )

    if set(dishes) != {
        f"D{i:04d}" for i in range(1, 3001)
    }:
        raise ValueError(
            "Expected dish IDs D0001 through D3000"
        )

    counts = Counter()

    for dish_id, dish in dishes.items():

        restaurant_id = dish["restaurant_id"]

        if restaurant_id not in restaurants:
            raise ValueError(
                f"{dish_id}: unknown restaurant {restaurant_id}"
            )

        if dish["jain_friendly"] and dish["veg_type"] != "veg":
            raise ValueError(
                f"{dish_id}: Jain dishes must be vegetarian"
            )

        counts[restaurant_id] += 1

    for restaurant_id in restaurants:

        if counts[restaurant_id] != 25:
            raise ValueError(
                f"{restaurant_id}: expected 25 dishes"
            )


# --------------------------------------------------
# 7. Insert and verify database records
# --------------------------------------------------

async def insert_and_verify(connection, table, records):
    """Insert missing records and verify stored values."""

    statement = insert(table).on_conflict_do_nothing(
        index_elements=["id"]
    )

    await connection.execute(
        statement,
        list(records.values()),
    )

    query = select(table).where(
        table.c.id.in_(list(records))
    )

    result = await connection.execute(query)

    saved = {
        row["id"]: dict(row)
        for row in result.mappings()
    }

    for record_id, expected in records.items():

        if saved.get(record_id) != expected:
            raise ValueError(
                f"{table.name}: data mismatch for {record_id}"
            )


# --------------------------------------------------
# 8. Seed PostgreSQL database
# --------------------------------------------------

async def seed_database(restaurants, dishes):
    """Import the entire dataset in one transaction."""

    sys.path.insert(0, str(BACKEND_DIR))

    from app.db.database import engine
    from app.db.models import Restaurant, Dish

    try:
        async with engine.begin() as connection:

            await insert_and_verify(
                connection,
                Restaurant.__table__,
                restaurants,
            )

            await insert_and_verify(
                connection,
                Dish.__table__,
                dishes,
            )

    finally:
        await engine.dispose()


# --------------------------------------------------
# 9. Main execution function
# --------------------------------------------------

def main():
    """Validate or import the official Twiggy dataset."""

    parser = argparse.ArgumentParser(
        description="Validate or seed Twiggy data"
    )

    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write to PostgreSQL",
    )

    args = parser.parse_args()

    restaurants = load_records(
        "restaurants.json",
        RestaurantSeed,
    )

    dishes = load_records(
        "dishes.json",
        DishSeed,
    )

    validate_dataset(restaurants, dishes)

    print(
        f"Validated {len(restaurants)} restaurants "
        f"and {len(dishes)} dishes."
    )

    if not args.apply:
        print("Validation only. No database changes.")
        return

    asyncio.run(
        seed_database(restaurants, dishes)
    )

    print("Database import verified and committed.")


# --------------------------------------------------
# 10. Script entry point
# --------------------------------------------------

if __name__ == "__main__":
    main()