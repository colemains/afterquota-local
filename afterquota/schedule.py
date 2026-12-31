import calendar
import re
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from urllib.parse import urlsplit


def string(value, limit, label, optional=False):
    if not isinstance(value, str) or len(value) > limit or "\0" in value:
        raise ValueError(f"{label} must be text up to {limit:,} characters.")
    value = value.strip()
    if not value and not optional:
        raise ValueError(f"{label} is required.")
    value.encode()
    return value


def zone(name):
    if name == "UTC":
        return UTC
    if not re.fullmatch(r"[a-zA-Z0-9_+/-]{1,80}", name):
        raise ValueError("Use an IANA time zone.")
    try:
        return ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError):
        raise ValueError("Unknown time zone. Select UTC or install tzdata.") from None


def model_name(value):
    v = string(value, 120, "Model")
    if ("cloud" in v or ".." in v or not re.fullmatch(
            r"[a-z0-9][a-z0-9_.-]*(?:/[a-z0-9][a-z0-9_.-]*)?(?::[a-z0-9][a-z0-9_.-]*)?", v)):
        raise ValueError("Use an installed local model such as qwen3:4b.")
    return v if ":" in v else v + ":latest"


def check_url(value):
    u = urlsplit(value)
    if (not value.isascii() or re.search(r"[\s\\\x00-\x1f\x7f]", value)
            or u.scheme != "https" or u.port not in (None, 443) or u.fragment
            or u.username is not None or not u.hostname
            or not re.fullmatch(r"[a-z0-9.-]+\.[a-z0-9-]+", u.hostname)):
        raise ValueError("Use a public HTTPS feed on port 443 without credentials or fragments.")
    return u


EVENTS = ("chat", "note", "document", "signal")


def signal_name(value):
    value = string(value, 64, "Signal")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", value):
        raise ValueError("Start the signal name with a letter or number. Use letters, numbers, dots, dashes or underscores.")
    return value


def normalize(raw):
    if not isinstance(raw, dict):
        raise ValueError("Expected a task specification.")
    kind, mode = raw.get("kind"), raw.get("mode")
    if kind not in ("search", "reminder", "feed", "ollama") or mode not in ("daily", "weekly", "monthly", "once", "interval", "event"):
        raise ValueError("Choose a valid action and frequency.")
    spec = dict(kind=kind, mode=mode, title=string(raw.get("title"), 120, "Name"),
                prompt=string(raw.get("prompt", ""), 8000, "Task text", kind == "feed"),
                tz=string(raw.get("tz", "UTC"), 80, "Time zone"))
    zone(spec["tz"])
    if mode == "event":
        if kind == "feed" or (kind == "ollama" and raw.get("url")):
            raise ValueError("Events support reminders, searches and local prompts without a feed.")
        if raw.get("event") not in EVENTS:
            raise ValueError("Choose a local event.")
        spec["event"] = raw["event"]
        if spec["event"] == "signal":
            spec["topic"] = signal_name(raw.get("topic"))
    elif mode == "interval":
        if ("seconds" in raw)==("minutes" in raw):
            raise ValueError("Supply exactly one of minutes or seconds.")
        unit = "seconds" if "seconds" in raw else "minutes"
        value = raw[unit]
        maximum = 31536000 if unit=="seconds" else 525600
        if type(value) is not int or not 1 <= value <= maximum:
            raise ValueError(f"Choose a whole interval from 1 to {maximum:,} {unit}.")
        if unit=="seconds" and value<60 and (kind=="feed" or (kind=="ollama" and raw.get("url"))):
            raise ValueError("Use at least 60 seconds between automatic public feed checks.")
        if unit=="seconds" and value%60==0:
            spec["minutes"] = value//60
        else:
            spec[unit] = value
    else:
        clock = string(raw.get("time"), 5, "Time")
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", clock):
            raise ValueError("Enter a time as HH:MM.")
        spec["time"] = clock
        if mode == "monthly":
            day = raw.get("day")
            if type(day) is not int or not 1 <= day <= 31:
                raise ValueError("Choose a day from 1 to 31.")
            spec["day"] = day
        if mode == "weekly":
            days = raw.get("days")
            if not isinstance(days, list) or not days or any(type(d) is not int or not 0 <= d <= 6 for d in days):
                raise ValueError("Choose at least one weekday.")
            spec["days"] = sorted(set(days))
        if mode == "once":
            spec["date"] = date.fromisoformat(string(raw.get("date"), 10, "Date")).isoformat()
    if kind in ("feed", "ollama"):
        link = string(raw.get("url", ""), 2048, "Feed URL", kind != "feed")
        if link:
            check_url(link)
            spec["url"] = link
    if kind == "ollama":
        spec.update(model=model_name(raw.get("model")), memory=raw.get("memory") is True)
    return spec


def next_due(spec, after, anchor=None):
    """Next UTC second, strictly after the supplied instant. Run once per local wall time."""
    if spec["mode"] == "event":
        return None
    if spec["mode"] == "interval":
        step = spec["seconds"] if "seconds" in spec else spec["minutes"] * 60
        base = after if anchor is None else anchor
        return int(base + ((after - base) // step + 1) * step)
    tz = zone(spec["tz"])
    today = datetime.fromtimestamp(after, tz).date()
    clock = time.fromisoformat(spec["time"])
    days = ([date.fromisoformat(spec["date"])] if spec["mode"] == "once"
            else [today + timedelta(days=n) for n in range(63 if spec["mode"] == "monthly" else 15)])
    for day in days:
        if day < today or ("days" in spec and day.weekday() not in spec["days"]):
            continue
        if spec["mode"] == "monthly" and day.day != min(spec["day"], calendar.monthrange(day.year,day.month)[1]):
            continue
        wall = datetime.combine(day, clock)
        while wall.date() == day:
            moment = wall.replace(tzinfo=tz, fold=0).astimezone(UTC)
            if moment.astimezone(tz).replace(tzinfo=None) == wall:
                if moment.timestamp() > after:
                    return int(moment.timestamp())
                break
            wall += timedelta(minutes=1)  # DST gap
    return None
