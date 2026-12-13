"""Is a looked-up route believable for an aircraft we heard at a given position?

ADSBDB maps a callsign to one origin and destination. That is sometimes stale or a
different leg of the same flight number, so the route is checked against geography.
"""
import math
from typing import Optional, Tuple

EARTH_RADIUS_KM = 6371.0
Position = Tuple[float, float]  # (latitude, longitude) in degrees


def _vector(point: Position):
    lat, lon = map(math.radians, point)
    return (math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon), math.sin(lat))


def _angle(a, b) -> float:
    return math.acos(max(-1.0, min(1.0, sum(i * j for i, j in zip(a, b)))))


def distance_km(a: Position, b: Position) -> float:
    return _angle(_vector(a), _vector(b)) * EARTH_RADIUS_KM


def distance_to_path_km(point: Position, origin: Position, destination: Position) -> float:
    """Shortest distance from point to the great-circle path between origin and destination."""
    p, a, b = _vector(point), _vector(origin), _vector(destination)
    nearest_end = min(_angle(p, a), _angle(p, b))
    normal = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
    length = math.sqrt(sum(i * i for i in normal))
    if length < 1e-9:
        return nearest_end * EARTH_RADIUS_KM
    normal = tuple(i / length for i in normal)
    off = sum(i * j for i, j in zip(p, normal))
    foot = tuple(i - off * n for i, n in zip(p, normal))
    foot_length = math.sqrt(sum(i * i for i in foot))
    if foot_length > 1e-9:
        foot = tuple(i / foot_length for i in foot)
        # the closest point of the full circle counts only if it lies between the two ends
        if abs(_angle(a, foot) + _angle(foot, b) - _angle(a, b)) < 1e-6:
            return abs(math.asin(max(-1.0, min(1.0, off)))) * EARTH_RADIUS_KM
    return nearest_end * EARTH_RADIUS_KM


def is_plausible(
    position: Optional[Position],
    origin: Optional[Position],
    destination: Optional[Position],
    max_off_path_km: float,
    off_path_fraction: float,
) -> bool:
    """Flights stray from the great circle, more so on long routes, hence the two limits."""
    if position is None or origin is None or destination is None:
        return False  # cannot check it: prefer no route over a wrong one
    allowed = max(max_off_path_km, off_path_fraction * distance_km(origin, destination))
    return distance_to_path_km(position, origin, destination) <= allowed
