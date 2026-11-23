from math import asin, cos, radians, sin, sqrt


def distance_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    earth_radius_meters = 6_371_000
    phi1, phi2 = radians(lat1), radians(lat2)
    delta_phi = radians(lat2 - lat1)
    delta_lambda = radians(lon2 - lon1)
    haversine = sin(delta_phi / 2) ** 2 + cos(phi1) * cos(phi2) * sin(delta_lambda / 2) ** 2
    return 2 * earth_radius_meters * asin(sqrt(min(1.0, haversine)))


def is_within_geofence(
    latitude: float,
    longitude: float,
    site_latitude: float,
    site_longitude: float,
    radius_meters: float,
) -> bool:
    return distance_meters(latitude, longitude, site_latitude, site_longitude) <= radius_meters
