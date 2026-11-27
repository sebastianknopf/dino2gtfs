"""Great-circle distance on the Earth sphere."""
import math

# Mean Earth radius in meters
EARTH_RADIUS = 6371008.8


def haversine(first: tuple[float, float], second: tuple[float, float]) -> float:
    """Return the great-circle distance in meters of two (latitude, longitude) points in degrees."""
    lat1, lon1, lat2, lon2 = map(math.radians, (*first, *second))
    a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS * math.asin(math.sqrt(a))
