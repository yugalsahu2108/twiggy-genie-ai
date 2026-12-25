from app.utils.distance import haversine_km


def estimate_eta_minutes(
    prep_minutes: int,
    restaurant_latitude: float,
    restaurant_longitude: float,
    customer_latitude: float | None,
    customer_longitude: float | None,
) -> int:
    """Calculate preparation time plus estimated travel time."""

    if customer_latitude is None or customer_longitude is None:
        return prep_minutes

    distance_km = haversine_km(
        customer_latitude,
        customer_longitude,
        restaurant_latitude,
        restaurant_longitude,
    )

    average_speed_km_per_hour = 20
    handoff_buffer_minutes = 5
    travel_minutes = (distance_km / average_speed_km_per_hour) * 60

    return round(prep_minutes + handoff_buffer_minutes + travel_minutes)