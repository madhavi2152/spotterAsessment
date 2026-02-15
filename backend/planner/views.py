from rest_framework.decorators import api_view
from rest_framework.response import Response
from rest_framework import status
from django.conf import settings

from .services.geocode import GeocodingError, geocode_one
from .services.hos import plan_hos_schedule
from .services.eld import render_eld_sheets
from .services.osrm import RoutingError, route_driving


@api_view(["GET"])
def health(_request):
    return Response({"ok": True})


def _bad_request(message: str, *, details=None):
    payload = {"ok": False, "error": {"message": message}}
    if details is not None:
        payload["error"]["details"] = details
    return Response(payload, status=status.HTTP_400_BAD_REQUEST)


@api_view(["POST"])
def plan_trip(request):
    """
    v1: geocode + route + HOS schedule + ELD logs (simplified but practical).
    """
    body = request.data if isinstance(request.data, dict) else {}

    current = str(body.get("currentLocation", "")).strip()
    pickup = str(body.get("pickupLocation", "")).strip()
    dropoff = str(body.get("dropoffLocation", "")).strip()

    if not current or not pickup or not dropoff:
        return _bad_request("Please provide currentLocation, pickupLocation, and dropoffLocation.")

    try:
        cycle_used = float(body.get("currentCycleUsedHrs", 0) or 0)
    except Exception:
        return _bad_request("currentCycleUsedHrs must be a number.")

    if cycle_used < 0 or cycle_used > 70:
        return _bad_request("currentCycleUsedHrs must be between 0 and 70.")

    try:
        p0 = geocode_one(current)
        p1 = geocode_one(pickup)
        p2 = geocode_one(dropoff)
    except GeocodingError as e:
        return _bad_request(str(e))

    try:
        r01 = route_driving([(p0.lat, p0.lon), (p1.lat, p1.lon)])
        r12 = route_driving([(p1.lat, p1.lon), (p2.lat, p2.lon)])
    except RoutingError as e:
        return _bad_request(str(e))

    meters_to_miles = 0.000621371
    total_distance_m = r01.distance_m + r12.distance_m
    total_duration_s = r01.duration_s + r12.duration_s

    drive_miles = total_distance_m * meters_to_miles
    drive_hours = total_duration_s / 3600.0

    hos = plan_hos_schedule(
        start_time=None,
        driving_hours=drive_hours,
        driving_miles=drive_miles,
        cycle_used_hours=cycle_used,
        drive_to_pickup_hours=r01.duration_s / 3600.0,
        drive_to_dropoff_hours=r12.duration_s / 3600.0,
        pickup_hours=1.0,
        dropoff_hours=1.0,
        fueling_every_miles=1000.0,
    )

    output_mode = "data_url" if not settings.DEBUG else "media"
    sheets = render_eld_sheets(hos.segments, output_mode=output_mode)

    return Response(
        {
            "ok": True,
            "inputs": {
                "currentLocation": current,
                "pickupLocation": pickup,
                "dropoffLocation": dropoff,
                "currentCycleUsedHrs": cycle_used,
            },
            "geocoded": {
                "current": {"lat": p0.lat, "lon": p0.lon, "label": p0.display_name},
                "pickup": {"lat": p1.lat, "lon": p1.lon, "label": p1.display_name},
                "dropoff": {"lat": p2.lat, "lon": p2.lon, "label": p2.display_name},
            },
            "route": {
                "distanceMiles": drive_miles,
                "durationHours": drive_hours,
                "legs": [
                    {
                        "from": "current",
                        "to": "pickup",
                        "distanceMiles": r01.distance_m * meters_to_miles,
                        "durationHours": r01.duration_s / 3600.0,
                        "geometry": r01.geometry_geojson,
                    },
                    {
                        "from": "pickup",
                        "to": "dropoff",
                        "distanceMiles": r12.distance_m * meters_to_miles,
                        "durationHours": r12.duration_s / 3600.0,
                        "geometry": r12.geometry_geojson,
                    },
                ],
            },
            "hos": {
                "cycleUsedStart": cycle_used,
                "cycleUsedEnd": hos.cycle_used_end,
                "segments": [
                    {
                        "start": s.start.isoformat(),
                        "end": s.end.isoformat(),
                        "status": s.status,
                        "label": s.label,
                        "durationHours": s.duration_hours,
                    }
                    for s in hos.segments
                ],
                "stops": [
                    {"at": st.at.isoformat(), "kind": st.kind, "label": st.label} for st in hos.stops
                ],
                "eldSheets": [
                    {"day": sh.day.isoformat(), "imageUrl": sh.image_url} for sh in sheets
                ],
                "notes": [
                    f"ELD image output mode: {output_mode}.",
                    "HOS is simplified: 70/8 is approximated using only the provided current cycle used hours; if exceeded we insert a 34-hour restart.",
                    "Fueling stop assumed at least every 1,000 miles (0.5h on-duty not driving).",
                    "Pickup and dropoff assumed 1 hour each (on-duty not driving).",
                ],
            },
        }
    )
