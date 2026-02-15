from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import List, Literal, Optional, Tuple


DutyStatus = Literal["off", "sb", "driving", "on"]


@dataclass(frozen=True)
class Segment:
    start: datetime
    end: datetime
    status: DutyStatus
    label: str

    @property
    def duration_hours(self) -> float:
        return (self.end - self.start).total_seconds() / 3600.0


@dataclass(frozen=True)
class Stop:
    at: datetime
    kind: Literal["pickup", "dropoff", "fuel", "break", "rest", "restart34"]
    label: str


@dataclass(frozen=True)
class PlanResult:
    segments: List[Segment]
    stops: List[Stop]
    total_on_duty_hours: float
    cycle_used_end: float


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def plan_hos_schedule(
    *,
    start_time: Optional[datetime],
    driving_hours: float,
    driving_miles: float,
    cycle_used_hours: float,
    drive_to_pickup_hours: Optional[float] = None,
    drive_to_dropoff_hours: Optional[float] = None,
    pickup_hours: float = 1.0,
    dropoff_hours: float = 1.0,
    fueling_every_miles: float = 1000.0,
    fueling_stop_hours: float = 0.5,
    break_after_driving_hours: float = 8.0,
    break_duration_hours: float = 0.5,
    max_driving_per_shift: float = 11.0,
    max_on_duty_window: float = 14.0,
    off_duty_between_shifts: float = 10.0,
    cycle_limit_hours: float = 70.0,
    restart34_hours: float = 34.0,
) -> PlanResult:
    """
    Practical (not perfect) HOS planner for property carriers.

    Assumptions / simplifications:
    - Start is considered the beginning of a new shift (we assume the driver already had 10+ consecutive hours off-duty)
    - 70/8 is approximated using only a single number 'cycle_used_hours' (no rolling-day distribution).
      If we would exceed 70, we insert a 34-hour restart to reset cycle to 0.
    - Break is inserted after 8 hours of cumulative driving since last 30+ minutes off-duty/sleeper.
    - Fueling stops are inserted at least every N miles (default 1000) and count as on-duty not driving.
    """
    if driving_hours < 0 or driving_miles < 0:
        raise ValueError("driving_hours and driving_miles must be non-negative")

    t = (start_time or _utc_now()).astimezone(timezone.utc).replace(microsecond=0)
    cycle_used = float(cycle_used_hours or 0.0)

    segments: List[Segment] = []
    stops: List[Stop] = []

    # Track shift-limits
    shift_start = t
    on_duty_since_shift_start = 0.0  # includes driving + on-duty not driving + breaks (we model break as off-duty but still consumes 14-hr window)
    driving_since_shift_start = 0.0
    driving_since_break = 0.0

    # Fueling plan: compute fueling points as driving-hours thresholds
    fuel_threshold_hours: List[float] = []
    if fueling_every_miles > 0 and driving_miles > fueling_every_miles:
        avg_speed = (driving_miles / driving_hours) if driving_hours > 0 else 0.0
        if avg_speed > 0:
            n = int(driving_miles // fueling_every_miles)
            for i in range(1, n + 1):
                miles_at = i * fueling_every_miles
                fuel_threshold_hours.append(miles_at / avg_speed)

    total_driving_done = 0.0
    next_fuel_idx = 0

    def add_segment(status: DutyStatus, hours: float, label: str) -> None:
        nonlocal t, cycle_used, on_duty_since_shift_start, driving_since_shift_start, driving_since_break
        if hours <= 0:
            return
        end = t + timedelta(hours=hours)
        segments.append(Segment(start=t, end=end, status=status, label=label))
        # Update shift window (14-hour) always advances with time, regardless of duty status.
        on_duty_since_shift_start += hours
        # Update cycle + driving counters
        if status in ("driving", "on"):
            cycle_used += hours
        if status == "driving":
            driving_since_shift_start += hours
            driving_since_break += hours
        if status in ("off", "sb"):
            # break resets the break counter if it's >= 30 min off-duty/sleeper
            if hours >= 0.5:
                driving_since_break = 0.0
        t = end

    def end_shift_with_rest(hours: float, kind: str, label: str) -> None:
        nonlocal shift_start, on_duty_since_shift_start, driving_since_shift_start, driving_since_break
        stops.append(Stop(at=t, kind=kind, label=label))
        add_segment("off", hours, label)
        # Start new shift after rest
        shift_start = t
        on_duty_since_shift_start = 0.0
        driving_since_shift_start = 0.0
        driving_since_break = 0.0

    def ensure_cycle_available(upcoming_on_duty_hours: float) -> None:
        nonlocal cycle_used
        if cycle_used + upcoming_on_duty_hours <= cycle_limit_hours:
            return
        # insert 34-hr restart
        stops.append(Stop(at=t, kind="restart34", label="34-hour restart (cycle reset)"))
        add_segment("off", restart34_hours, "34-hour restart (cycle reset)")
        cycle_used = 0.0
        # also resets shift (since 34 > 10)
        nonlocal shift_start, on_duty_since_shift_start, driving_since_shift_start, driving_since_break
        shift_start = t
        on_duty_since_shift_start = 0.0
        driving_since_shift_start = 0.0
        driving_since_break = 0.0

    def ensure_shift_time_available(task_hours: float) -> None:
        # If we can't fit within 14-hour window, rest and start a new shift.
        nonlocal on_duty_since_shift_start
        if on_duty_since_shift_start + task_hours <= max_on_duty_window:
            return
        end_shift_with_rest(off_duty_between_shifts, "rest", "10-hour off-duty (shift reset)")

    def maybe_break() -> None:
        nonlocal driving_since_break
        if driving_since_break < break_after_driving_hours:
            return
        # Need a 30-min break before more driving
        stops.append(Stop(at=t, kind="break", label="30-minute break"))
        add_segment("off", break_duration_hours, "30-minute break")

    def drive(hours: float, label: str) -> None:
        nonlocal total_driving_done, next_fuel_idx
        remaining = hours
        while remaining > 1e-6:
            maybe_break()

            # compute constraints
            drive_left = max_driving_per_shift - driving_since_shift_start
            window_left = max_on_duty_window - on_duty_since_shift_start
            break_left = break_after_driving_hours - driving_since_break
            if break_left < 1e-6:
                break_left = 0.0

            # if no time left, reset shift
            if drive_left <= 1e-6 or window_left <= 1e-6:
                end_shift_with_rest(off_duty_between_shifts, "rest", "10-hour off-duty (shift reset)")
                continue

            chunk = min(remaining, drive_left, window_left)
            if break_left > 0:
                chunk = min(chunk, break_left)

            # fuel split
            if next_fuel_idx < len(fuel_threshold_hours):
                fuel_at = fuel_threshold_hours[next_fuel_idx]
                fuel_in = fuel_at - total_driving_done
                if fuel_in <= 1e-6:
                    # already at/over threshold; insert fuel stop
                    stops.append(Stop(at=t, kind="fuel", label="Fuel stop"))
                    ensure_cycle_available(fueling_stop_hours)
                    ensure_shift_time_available(fueling_stop_hours)
                    add_segment("on", fueling_stop_hours, "Fuel stop")
                    next_fuel_idx += 1
                    continue
                if fuel_in < chunk:
                    chunk = fuel_in

            # Ensure cycle space for this driving chunk
            ensure_cycle_available(chunk)

            add_segment("driving", chunk, label)
            total_driving_done += chunk
            remaining -= chunk

            # If we exactly hit fuel threshold, insert fuel stop next loop iteration

    # Sequence: drive to pickup, pickup, drive to dropoff, dropoff
    if drive_to_pickup_hours is None or drive_to_dropoff_hours is None:
        drive_to_pickup = driving_hours * 0.45
        drive_to_dropoff = max(0.0, driving_hours - drive_to_pickup)
    else:
        drive_to_pickup = max(0.0, float(drive_to_pickup_hours))
        drive_to_dropoff = max(0.0, float(drive_to_dropoff_hours))

    drive(drive_to_pickup, "Drive to pickup")

    stops.append(Stop(at=t, kind="pickup", label="Pickup (1 hour)"))
    ensure_cycle_available(pickup_hours)
    ensure_shift_time_available(pickup_hours)
    add_segment("on", pickup_hours, "Pickup")

    drive(drive_to_dropoff, "Drive to dropoff")

    stops.append(Stop(at=t, kind="dropoff", label="Dropoff (1 hour)"))
    ensure_cycle_available(dropoff_hours)
    ensure_shift_time_available(dropoff_hours)
    add_segment("on", dropoff_hours, "Dropoff")

    total_on_duty = sum(s.duration_hours for s in segments if s.status in ("driving", "on"))
    return PlanResult(segments=segments, stops=stops, total_on_duty_hours=total_on_duty, cycle_used_end=cycle_used)


