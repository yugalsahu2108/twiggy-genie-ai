"""Allow profiles to opt out of diet filtering."""

from typing import Sequence, Union

from alembic import op


revision: str = "b7f4a1c2d9e0"
down_revision: Union[str, Sequence[str], None] = "e4084fe67961"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_profiles_diet", "profiles", type_="check")
    op.create_check_constraint(
        "ck_profiles_diet",
        "profiles",
        "diet IN ('any', 'veg', 'jain', 'eggetarian', 'nonveg')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_profiles_diet", "profiles", type_="check")
    op.create_check_constraint(
        "ck_profiles_diet",
        "profiles",
        "diet IN ('veg', 'jain', 'eggetarian', 'nonveg')",
    )
