import os
import urllib.parse
from dataclasses import dataclass
from typing import Any, Dict, List, Tuple

from .http import http_get_json


class RoutingError(Exception):
    pass


@dataclass(frozen=True)
class Route:
    distance_m: float
    duration_s: float
    geometry_geojson: Dict[str, Any]  # LineString


def _coords_param(coords: List[Tuple[float, float]]) -> str:
    # OSRM expects lon,lat
    return ";".join([f"{lon:.6f},{lat:.6f}" for lat, lon in coords])


def route_driving(coords: List[Tuple[float, float]]) -> Route:
    if len(coords) < 2:
        raise RoutingError("Need at least 2 coordinates.")

    # Default to HTTP to avoid occasional local SSL/TLS handshake issues with some Python/OpenSSL builds.
    # You can override via OSRM_BASE_URL to force HTTPS if desired.
    base = os.getenv("OSRM_BASE_URL", "http://router.project-osrm.org")
    coord_str = _coords_param(coords)

    params = {
        "overview": "full",
        "geometries": "geojson",
        "steps": "false",
        "annotations": "false",
    }
    url = f"{base}/route/v1/driving/{coord_str}?{urllib.parse.urlencode(params)}"
    try:
        res = http_get_json(
            url, headers={"User-Agent": "SpotterAssessment (local dev)"}, cache_max_age_seconds=7 * 24 * 3600
        )
    except Exception as e:
        raise RoutingError(f"OSRM request failed: {e}") from e
    if res.status < 200 or res.status >= 300:
        raise RoutingError(f"OSRM failed ({res.status})")

    payload = res.json or {}
    if payload.get("code") != "Ok" or not payload.get("routes"):
        raise RoutingError("No route found.")

    r0 = payload["routes"][0]
    try:
        return Route(
            distance_m=float(r0["distance"]),
            duration_s=float(r0["duration"]),
            geometry_geojson=r0["geometry"],
        )
    except Exception as e:
        raise RoutingError("Unexpected OSRM response.") from e


