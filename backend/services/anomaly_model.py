from collections import defaultdict, deque
from statistics import mean, pstdev
import time
from database import source_thresholds_collection


WINDOW_SIZE = 100
MIN_BASELINE = 20
ERROR_BURST_THRESHOLD = 5

SUSPICIOUS_TERMS = (
    "exception",
    "traceback",
    "failed",
    "failure",
    "timeout",
    "timed out",
    "denied",
    "refused",
    "unavailable",
    "fatal",
    "panic",
    "crash",
    "outofmemory",
    "segmentation fault",
)

source_windows = defaultdict(lambda: {
    "message_lengths": deque(maxlen=WINDOW_SIZE),
    "error_flags": deque(maxlen=WINDOW_SIZE),
})

threshold_cache = {}
CACHE_TTL = 60

def get_source_threshold(source):
    now = time.time()
    if source in threshold_cache and now - threshold_cache[source]["time"] < CACHE_TTL:
        return threshold_cache[source]["value"]

    doc = source_thresholds_collection.find_one({"source": source})
    value = doc.get("threshold", -0.35) if doc else -0.35
    
    threshold_cache[source] = {"value": value, "time": now}
    return value



def detect_anomaly(features, log=None):
    level_score, message_length, hour = features
    log = log or {}
    message = log.get("message", "").lower()
    source = log.get("source") or "unknown"

    score = 0.0
    reasons = []

    if level_score >= 3:
        score -= 0.45
        reasons.append("error_level")
    elif level_score == 2:
        score -= 0.15
        reasons.append("warning_level")

    matched_terms = [term for term in SUSPICIOUS_TERMS if term in message]
    if matched_terms:
        score -= min(0.35, 0.12 * len(matched_terms))
        reasons.append("suspicious_terms")

    window = source_windows[source]
    lengths = list(window["message_lengths"])
    error_flags = list(window["error_flags"])

    if len(lengths) >= MIN_BASELINE:
        baseline_mean = mean(lengths)
        baseline_std = pstdev(lengths) or 1

        if message_length > baseline_mean + (3 * baseline_std):
            score -= 0.25
            reasons.append("message_length_spike")

    recent_errors = sum(error_flags[-10:])
    if level_score >= 3 and recent_errors >= ERROR_BURST_THRESHOLD:
        score -= 0.35
        reasons.append("error_burst")

    if hour < 6 and (level_score >= 3 or matched_terms):
        score -= 0.1
        reasons.append("off_hours_error")

    window["message_lengths"].append(message_length)
    window["error_flags"].append(1 if level_score >= 3 else 0)

    threshold = get_source_threshold(source)
    prediction = -1 if score <= threshold else 1

    return prediction, score, reasons
