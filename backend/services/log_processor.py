from datetime import datetime, timezone

def process_log(log):
    level_map = {
        "DEBUG": 0,
        "INFO": 1,
        "WARN": 2,
        "WARNING": 2,
        "ERROR": 3,
        "CRITICAL": 3,
        "FATAL": 3,
    }

    level = level_map.get(log.get("level", "INFO").upper(), 1)
    message_length = len(log.get("message", ""))
    dt = datetime.fromisoformat(log["timestamp"])

    # If no timezone → assume UTC
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)

    # Convert to local time (IST)
    local_dt = dt.astimezone()

    hour = local_dt.hour

    return [level, message_length, hour]
