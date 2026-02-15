import json
import os
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Tuple


@dataclass(frozen=True)
class CachedResponse:
    url: str
    status: int
    json: Any


def _cache_dir() -> Path:
    base = os.getenv("SPOTTER_CACHE_DIR")
    if base:
        return Path(base)
    return Path(__file__).resolve().parents[2] / "cache"


def _cache_key(url: str) -> str:
    # filesystem-safe key
    return urllib.parse.quote(url, safe="").replace("%", "_")


def _read_cache(path: Path, max_age_seconds: int) -> Optional[Dict[str, Any]]:
    if not path.exists():
        return None
    try:
        st = path.stat()
        if max_age_seconds > 0 and (time.time() - st.st_mtime) > max_age_seconds:
            return None
        return json.loads(path.read_text("utf-8"))
    except Exception:
        return None


def _write_cache(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def http_get_json(
    url: str,
    *,
    headers: Optional[Dict[str, str]] = None,
    cache_max_age_seconds: int = 7 * 24 * 3600,
    timeout_seconds: int = 20,
) -> CachedResponse:
    """
    Tiny GET+JSON helper with file cache to be polite to free public endpoints (Nominatim/OSRM).
    """
    cache_path = _cache_dir() / f"{_cache_key(url)}.json"
    cached = _read_cache(cache_path, cache_max_age_seconds)
    if cached is not None:
        return CachedResponse(url=url, status=int(cached.get("status", 200)), json=cached.get("json"))

    req = urllib.request.Request(url, method="GET")
    req.add_header("Accept", "application/json")
    if headers:
        for k, v in headers.items():
            req.add_header(k, v)

    with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
        status = int(getattr(resp, "status", 200))
        body = resp.read().decode("utf-8")
        payload = json.loads(body) if body else None

    _write_cache(cache_path, {"status": status, "json": payload})
    return CachedResponse(url=url, status=status, json=payload)


