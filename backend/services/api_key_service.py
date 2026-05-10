import hashlib
import hmac
import secrets
from datetime import datetime, timezone

from config import JWT_SECRET
from database import api_keys_collection


API_KEY_PREFIX = "lm_live_"


def hash_api_key(api_key):
    return hmac.HMAC(
        JWT_SECRET.encode("utf-8"),
        api_key.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def create_api_key(user, name, allowed_sources=None):
    raw_key = f"{API_KEY_PREFIX}{secrets.token_urlsafe(32)}"
    now = datetime.now(timezone.utc).isoformat()

    api_keys_collection.insert_one({
        "user": user,
        "name": name,
        "key_hash": hash_api_key(raw_key),
        "allowed_sources": allowed_sources or [],
        "created_at": now,
        "last_used_at": None,
        "revoked": False,
    })

    return raw_key


def verify_api_key(api_key):
    if not api_key or not api_key.startswith(API_KEY_PREFIX):
        return None

    key_hash = hash_api_key(api_key)
    record = api_keys_collection.find_one({
        "key_hash": key_hash,
        "revoked": False,
    })

    if not record:
        return None

    api_keys_collection.update_one(
        {"_id": record["_id"]},
        {"$set": {"last_used_at": datetime.now(timezone.utc).isoformat()}},
    )

    return record
