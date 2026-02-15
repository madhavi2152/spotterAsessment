from __future__ import annotations

import base64
import io
import os
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Literal, Optional, Tuple

from django.conf import settings
from PIL import Image, ImageDraw, ImageFont

from .hos import DutyStatus, Segment


@dataclass(frozen=True)
class EldSheet:
    day: date
    image_url: str  # can be a /media URL OR a data: URL
    image_path: Optional[str] = None  # relative to MEDIA_ROOT when output_mode="media"


# These coordinates are tuned to the provided `blank-paper-log.png` (513x518)
GRID_X1 = 61
GRID_X2 = 468
GRID_Y_TOP = 156
GRID_Y_BOTTOM = 272

ROW_Y: Dict[DutyStatus, int] = {
    "off": 180,
    "sb": 206,
    "driving": 232,
    "on": 258,
}


def _clamp(v: float, a: float, b: float) -> float:
    return max(a, min(b, v))


def _x_for_minute(minute_of_day: float) -> float:
    # 0..1440 maps to x1..x2
    frac = _clamp(minute_of_day / 1440.0, 0.0, 1.0)
    return GRID_X1 + frac * (GRID_X2 - GRID_X1)


def _load_template() -> Image.Image:
    # Prefer the template in planner assets
    p = Path(__file__).resolve().parents[1] / "assets" / "blank-paper-log.png"
    if not p.exists():
        # fallback to project root copy if available
        p = Path(settings.BASE_DIR).parent / "blank-paper-log.png"
    return Image.open(p).convert("RGBA")


def _day_bounds(d: date) -> Tuple[datetime, datetime]:
    start = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    return start, end


def _segments_for_day(segments: List[Segment], d: date) -> List[Segment]:
    day_start, day_end = _day_bounds(d)
    out: List[Segment] = []
    for s in segments:
        if s.end <= day_start or s.start >= day_end:
            continue
        st = max(s.start, day_start)
        en = min(s.end, day_end)
        out.append(Segment(start=st, end=en, status=s.status, label=s.label))
    return out


def render_eld_sheets(
    segments: List[Segment],
    *,
    output_mode: Literal["media", "data_url"] = "media",
) -> List[EldSheet]:
    if not segments:
        return []

    # Determine covered dates (UTC)
    start_day = segments[0].start.astimezone(timezone.utc).date()
    end_day = segments[-1].end.astimezone(timezone.utc).date()

    days: List[date] = []
    d = start_day
    while d <= end_day:
        days.append(d)
        d = d + timedelta(days=1)

    rel_dir: Optional[Path] = None
    abs_dir: Optional[Path] = None
    if output_mode == "media":
        job_id = uuid.uuid4().hex
        rel_dir = Path("eld") / job_id
        abs_dir = Path(settings.MEDIA_ROOT) / rel_dir
        abs_dir.mkdir(parents=True, exist_ok=True)

    sheets: List[EldSheet] = []

    for day in days:
        img = _load_template()
        draw = ImageDraw.Draw(img)

        # Lightly write the date near the top-left "month/day/year" area
        try:
            font = ImageFont.load_default()
        except Exception:
            font = None
        draw.text((255, 17), day.strftime("%m/%d/%Y"), fill=(0, 0, 0, 255), font=font)

        day_start, _ = _day_bounds(day)
        day_segments = _segments_for_day(segments, day)

        # Draw segments: horizontal line at row + vertical transitions
        last_end_x = None
        last_status = None
        for s in day_segments:
            start_min = (s.start - day_start).total_seconds() / 60.0
            end_min = (s.end - day_start).total_seconds() / 60.0
            x_start = _x_for_minute(start_min)
            x_end = _x_for_minute(end_min)
            y = ROW_Y.get(s.status, ROW_Y["off"])

            # horizontal segment
            draw.line([(x_start, y), (x_end, y)], fill=(0, 0, 0, 255), width=3)

            # transition line from previous status
            if last_end_x is not None and last_status is not None and abs(x_start - last_end_x) < 2.0:
                y_prev = ROW_Y.get(last_status, ROW_Y["off"])
                draw.line([(x_start, y_prev), (x_start, y)], fill=(0, 0, 0, 255), width=2)

            last_end_x = x_end
            last_status = s.status

        if output_mode == "data_url":
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            sheets.append(EldSheet(day=day, image_url=f"data:image/png;base64,{b64}"))
        else:
            assert rel_dir is not None and abs_dir is not None
            filename = f"{day.isoformat()}.png"
            rel_path = str(rel_dir / filename)
            abs_path = abs_dir / filename
            img.save(abs_path)
            sheets.append(EldSheet(day=day, image_url=f"{settings.MEDIA_URL}{rel_path}", image_path=rel_path))

    return sheets


