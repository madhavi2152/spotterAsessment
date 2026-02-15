import os
import urllib.parse
from dataclasses import dataclass
from typing import Optional

from .http import http_get_json


@dataclass(frozen=True)
class GeoPoint:
    lat: float
    lon: float
    display_name: str


class GeocodingError(Exception):
    pass


def geocode_one(query: str) -> GeoPoint:
    q = (query or "").strip()
    if len(q) < 3:
        raise GeocodingError("Query must be at least 3 characters.")

    base = os.getenv("NOMINATIM_BASE_URL", "https://nominatim.openstreetmap.org")
    params = {
        "q": q,
        "format": "json",
        "limit": "1",
    }
    url = f"{base}/search?{urllib.parse.urlencode(params)}"

    ua = os.getenv("NOMINATIM_USER_AGENT", "SpotterAssessment (local dev)")
    try:
        res = http_get_json(url, headers={"User-Agent": ua}, cache_max_age_seconds=7 * 24 * 3600)
    except Exception as e:
        raise GeocodingError(f"Nominatim request failed: {e}") from e
    if res.status < 200 or res.status >= 300:
        raise GeocodingError(f"Nominatim failed ({res.status})")

    data = res.json or []
    if not data:
        raise GeocodingError(f"No results for '{q}'.")

    top = data[0]
    try:
        return GeoPoint(
            lat=float(top["lat"]),
            lon=float(top["lon"]),
            display_name=str(top.get("display_name") or q),
        )
    except Exception as e:
        raise GeocodingError("Unexpected geocoding response.") from e


