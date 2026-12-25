from dataclasses import dataclass


@dataclass(frozen=True)
class OrderTotals:
    subtotal: int
    tax_amount: int
    delivery_fee: int
    total: int


def calculate_order_totals(subtotal: int) -> OrderTotals:
    tax_amount = round(subtotal * 0.05)
    delivery_fee = 0 if subtotal >= 500 else 40
    return OrderTotals(
        subtotal=subtotal,
        tax_amount=tax_amount,
        delivery_fee=delivery_fee,
        total=subtotal + tax_amount + delivery_fee,
    )
