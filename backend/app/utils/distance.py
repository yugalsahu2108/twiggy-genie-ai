from math import asin, cos, radians, sin, sqrt


def haversine_km(
    latitude_one: float,
    longitude_one: float,
    latitude_two: float,
    longitude_two: float,
) -> float:
    """Calculate the distance between two coordinates in kilometres."""

    earth_radius_km = 6371.0

    latitude_difference = radians(latitude_two - latitude_one)
    longitude_difference = radians(longitude_two - longitude_one)

    value = (
        sin(latitude_difference / 2) ** 2
        + cos(radians(latitude_one))
        * cos(radians(latitude_two))
        * sin(longitude_difference / 2) ** 2
    )

    return earth_radius_km * 2 * asin(sqrt(value))