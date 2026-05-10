import argparse
import os
import json
import re
import socket
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


LEVEL_PATTERN = re.compile(r"\b(CRITICAL|ERROR|WARN|WARNING|INFO|DEBUG|TRACE)\b", re.IGNORECASE)
LEVEL_ALIASES = {
    "WARNING": "WARN",
    "CRITICAL": "ERROR",
    "TRACE": "DEBUG",
}


def detect_level(line):
    match = LEVEL_PATTERN.search(line)
    if not match:
        return "INFO"

    level = match.group(1).upper()
    return LEVEL_ALIASES.get(level, level)


def follow_file(path, from_start=False):
    with path.open("r", encoding="utf-8", errors="replace") as file:
        if not from_start:
            file.seek(0, os.SEEK_END)

        while True:
            line = file.readline()
            if line:
                yield line.rstrip("\r\n")
                continue

            time.sleep(0.5)


def send_log(api_url, api_key, token, payload, retries):
    endpoint = f"{api_url.rstrip('/')}/log"
    body = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
    }

    if api_key:
        headers["X-API-Key"] = api_key
    else:
        headers["Authorization"] = f"Bearer {token}"

    for attempt in range(retries + 1):
        try:
            request = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")

            with urllib.request.urlopen(request, timeout=10) as response:
                pass
            return True

        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                print("authentication failed; check the API key or bearer token", file=sys.stderr)
                return False

            if attempt >= retries:
                print(f"failed to send log after {retries + 1} attempts: HTTP {exc.code}", file=sys.stderr)
                return False

            time.sleep(min(2 ** attempt, 10))

        except (OSError, RuntimeError) as exc:
            if attempt >= retries:
                print(f"failed to send log after {retries + 1} attempts: {exc}", file=sys.stderr)
                return False

            time.sleep(min(2 ** attempt, 10))


def parse_args():
    parser = argparse.ArgumentParser(
        description="Tail a local log file and stream new lines to the AI log monitoring API."
    )
    parser.add_argument("--file", required=True, help="Path to the log file to follow.")
    parser.add_argument("--api-url", default="http://127.0.0.1:8000", help="Base URL of the FastAPI backend.")
    parser.add_argument(
        "--token",
        default=os.getenv("LOG_MONITOR_TOKEN"),
        help="Bearer token from the dashboard login response. Defaults to LOG_MONITOR_TOKEN.",
    )
    parser.add_argument(
        "--api-key",
        default=os.getenv("LOG_MONITOR_API_KEY"),
        help="Shipper API key. Defaults to LOG_MONITOR_API_KEY.",
    )
    parser.add_argument("--source", help="Logical service/system name. Defaults to the file name.")
    parser.add_argument("--from-start", action="store_true", help="Send existing lines before following new lines.")
    parser.add_argument("--retries", type=int, default=3, help="Retry count for failed sends.")
    return parser.parse_args()


def main():
    args = parse_args()

    if not args.api_key and not args.token:
        print("missing credential: pass --api-key, --token, LOG_MONITOR_API_KEY, or LOG_MONITOR_TOKEN", file=sys.stderr)
        return 2

    path = Path(args.file).expanduser().resolve()
    if not path.exists() or not path.is_file():
        print(f"log file not found: {path}", file=sys.stderr)
        return 2

    source = args.source or path.name
    host = socket.gethostname()

    print(f"streaming {path} to {args.api_url.rstrip('/')} as source={source}")

    sent = 0

    for line in follow_file(path, from_start=args.from_start):
        if not line.strip():
            continue

        payload = {
            "level": detect_level(line),
            "message": line,
            "source": source,
            "host": host,
            "path": str(path),
        }

        if send_log(args.api_url, args.api_key, args.token, payload, args.retries):
            sent += 1
            print(f"sent {sent}: {payload['level']} {line[:100]}")


if __name__ == "__main__":
    raise SystemExit(main())
