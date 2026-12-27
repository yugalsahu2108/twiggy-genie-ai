from app.utils.distance import haversine_km


CITY_COORDINATES = {
    "bengaluru": (12.9716, 77.5946),
    "bangalore": (12.9716, 77.5946),
    "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090),
    "new delhi": (28.6139, 77.2090),
    "hyderabad": (17.3850, 78.4867),
    "chennai": (13.0827, 80.2707),
    "pune": (18.5204, 73.8567),
}


def delivery_point(city: str, latitude: float | None, longitude: float | None):
    """Use a known city centre only when an address pin is unavailable."""
    if latitude is not None and longitude is not None:
        return latitude, longitude, "coordinates"
    centre = CITY_COORDINATES.get(city.strip().casefold())
    if centre:
        return *centre, "city_center"
    return None, None, "prep_only"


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
