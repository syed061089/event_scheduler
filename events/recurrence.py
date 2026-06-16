from datetime import datetime
from dateutil.rrule import rrulestr
from dateutil import tz

try:
    from zoneinfo import ZoneInfo  # Python 3.9+
except Exception:
    ZoneInfo = None


def _to_zone(dt, tzname):
    if dt.tzinfo is not None:
        return dt
    if ZoneInfo:
        return dt.replace(tzinfo=ZoneInfo(tzname))
    else:
        return dt.replace(tzinfo=tz.gettz(tzname))


def expand_rrule(rrule_text, dtstart, timezone_str, range_start, range_end):
    """
    Expand an RRULE text into occurrence start datetimes between range_start and range_end.
    All datetimes returned are timezone-aware in UTC.

    rrule_text: string like 'FREQ=WEEKLY;BYDAY=MO'
    dtstart: naive or tz-aware datetime representing local start (in timezone_str)
    timezone_str: IANA timezone name
    range_start, range_end: datetimes in UTC (tz-aware)
    """
    # ensure dtstart has tz in the event timezone
    local_dtstart = _to_zone(dtstart, timezone_str)
    # build full rrule string including DTSTART if not present
    if 'DTSTART' not in rrule_text.upper():
        full = f"DTSTART:{local_dtstart.strftime('%Y%m%dT%H%M%S')}\nRRULE:{rrule_text}"
        rule = rrulestr(full, forceset=True)
    else:
        rule = rrulestr(rrule_text, forceset=True)

    # iterate occurrences between range_start and range_end
    occs = []
    for occ in rule.between(range_start.astimezone(tz.UTC).replace(tzinfo=None), range_end.astimezone(tz.UTC).replace(tzinfo=None), inc=True):
        # occ is naive in UTC? dateutil returns naive when DTSTART naive; to be safe attach timezone
        if occ.tzinfo is None:
            # occ is in local time as naive; interpret as local timezone
            local_occ = _to_zone(occ, timezone_str)
        else:
            local_occ = occ
        # convert to UTC
        utc_occ = local_occ.astimezone(tz.UTC)
        occs.append(utc_occ)
    return occs
