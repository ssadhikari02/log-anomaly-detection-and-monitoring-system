import asyncio
import json

from fastapi import FastAPI, Depends, Header, HTTPException, WebSocket, WebSocketDisconnect, status
from fastapi.security import HTTPBearer
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from bson import ObjectId
from bson.errors import InvalidId

from redis_client import r, STREAM_NAME
from database import anomalies_collection, api_keys_collection, users_collection, chat_history_collection, source_thresholds_collection, incidents_collection
from services.auth_service import *
from services.genai_service import generate_explanation, generate_chat_response
from services.api_key_service import create_api_key, verify_api_key

from datetime import datetime, timezone

app = FastAPI()
security = HTTPBearer(auto_error=False)

# ✅ CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# =========================
# 🔐 AUTH HELPERS
# =========================

def get_current_user(token=Depends(security)):
    if token is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )

    try:
        payload = decode_token(token.credentials)
        return payload["username"]
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token",
        )


def get_username_from_token(token: str):
    try:
        payload = decode_token(token)
        return payload["username"]
    except Exception:
        return None


def get_log_ingest_identity(
    x_api_key: str = Header(default=None),
    token=Depends(security),
):
    if x_api_key:
        api_key = verify_api_key(x_api_key)
        if not api_key:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid API key",
            )

        return {
            "user": api_key["user"],
            "credential_type": "api_key",
            "allowed_sources": api_key.get("allowed_sources", []),
            "api_key_name": api_key.get("name"),
        }

    if token is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )

    try:
        payload = decode_token(token.credentials)
        return {
            "user": payload["username"],
            "credential_type": "jwt",
            "allowed_sources": [],
            "api_key_name": None,
        }
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token",
        )


def publish_log(log, user, credential_type="jwt"):
    enriched = {
        **log,
        "user": user,
        "ingest_credential_type": credential_type,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    r.xadd(STREAM_NAME, serialize_stream_fields(enriched))


def serialize_stream_fields(log):
    fields = {}

    for key, value in log.items():
        if value is None:
            continue

        if isinstance(value, (dict, list)):
            fields[key] = json.dumps(value)
        else:
            fields[key] = str(value)

    return fields


def otel_value(value):
    if not isinstance(value, dict):
        return value

    for key in ("stringValue", "intValue", "doubleValue", "boolValue"):
        if key in value:
            return value[key]

    if "arrayValue" in value:
        return [otel_value(item) for item in value["arrayValue"].get("values", [])]

    if "kvlistValue" in value:
        return {
            item.get("key"): otel_value(item.get("value", {}))
            for item in value["kvlistValue"].get("values", [])
        }

    return value


def otel_attributes(attributes):
    parsed = {}

    for attribute in attributes or []:
        key = attribute.get("key")
        if key:
            parsed[key] = otel_value(attribute.get("value", {}))

    return parsed


def otel_timestamp(timestamp_unix_nano):
    if not timestamp_unix_nano:
        return datetime.now(timezone.utc).isoformat()

    try:
        seconds = int(timestamp_unix_nano) / 1_000_000_000
        return datetime.fromtimestamp(seconds, timezone.utc).isoformat()
    except (TypeError, ValueError, OSError):
        return datetime.now(timezone.utc).isoformat()


def otel_body(body):
    value = otel_value(body or {})
    return value if isinstance(value, str) else json.dumps(value)


# =========================
# 📥 LOG INGESTION
# =========================

@app.post("/log")
def ingest_log(log: dict, identity=Depends(get_log_ingest_identity)):
    source = log.get("source")
    allowed_sources = identity["allowed_sources"]

    if allowed_sources and source not in allowed_sources:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="API key is not allowed to ingest this source",
        )

    publish_log(log, identity["user"], identity["credential_type"])

    return {"status": "log added to stream"}


@app.post("/v1/logs")
def ingest_otel_logs(payload: dict, identity=Depends(get_log_ingest_identity)):
    ingested = 0
    allowed_sources = identity["allowed_sources"]

    for resource_log in payload.get("resourceLogs", []):
        resource_attrs = otel_attributes(resource_log.get("resource", {}).get("attributes", []))

        for scope_log in resource_log.get("scopeLogs", []):
            for record in scope_log.get("logRecords", []):
                attrs = otel_attributes(record.get("attributes", []))
                source = (
                    attrs.get("service.name")
                    or resource_attrs.get("service.name")
                    or attrs.get("source")
                    or "otel"
                )

                if allowed_sources and source not in allowed_sources:
                    continue

                log = {
                    "level": (record.get("severityText") or attrs.get("level") or "INFO").upper(),
                    "message": otel_body(record.get("body")),
                    "source": source,
                    "host": attrs.get("host.name") or resource_attrs.get("host.name"),
                    "otel_trace_id": record.get("traceId"),
                    "otel_span_id": record.get("spanId"),
                    "otel_attributes": attrs,
                    "otel_resource": resource_attrs,
                    "original_timestamp": otel_timestamp(record.get("timeUnixNano")),
                }

                publish_log(log, identity["user"], identity["credential_type"])
                ingested += 1

    return {"status": "logs ingested", "count": ingested}


# =========================
# 🔴 LIVE LOG STREAM
# =========================

@app.websocket("/logs/stream")
async def stream_logs(websocket: WebSocket):
    token = websocket.query_params.get("token")
    user = get_username_from_token(token) if token else None

    if not user:
        await websocket.close(code=1008)
        return

    await websocket.accept()
    last_id = "$"

    try:
        while True:
            messages = await asyncio.to_thread(
                r.xread,
                {STREAM_NAME: last_id},
                block=5000,
                count=20,
            )

            for stream, entries in messages:
                for msg_id, log in entries:
                    last_id = msg_id

                    if log.get("user") != user:
                        continue

                    await websocket.send_json(log)

    except WebSocketDisconnect:
        return
    except Exception:
        await websocket.close(code=1011)
        return


@app.get("/logs/stream/sse")
async def stream_logs_sse(token: str):
    user = get_username_from_token(token) if token else None

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token",
        )

    async def event_generator():
        last_id = "$"

        while True:
            messages = await asyncio.to_thread(
                r.xread,
                {STREAM_NAME: last_id},
                block=5000,
                count=20,
            )

            if not messages:
                yield ": keepalive\n\n"
                continue

            for stream, entries in messages:
                for msg_id, log in entries:
                    last_id = msg_id

                    if log.get("user") != user:
                        continue

                    yield f"data: {json.dumps(log)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
    )


# =========================
# 📊 GET ANOMALIES (USER-SPECIFIC)
# =========================

@app.get("/anomalies")
def get_anomalies(user=Depends(get_current_user)):
    data = list(anomalies_collection.find({"user": user}))

    for item in data:
        item["_id"] = str(item["_id"])

        if "log" in item and "_id" in item["log"]:
            item["log"]["_id"] = str(item["log"]["_id"])

    return data


@app.post("/anomalies/{anomaly_id}/explain")
async def explain_anomaly(anomaly_id: str, user=Depends(get_current_user)):
    try:
        object_id = ObjectId(anomaly_id)
    except InvalidId:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid anomaly id",
        )

    anomaly = anomalies_collection.find_one({"_id": object_id, "user": user})
    if not anomaly:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Anomaly not found",
        )

    existing_explanation = anomaly.get("explanation")
    existing_status = anomaly.get("explanation_status")

    if existing_explanation and existing_status == "ready":
        return {
            "explanation": existing_explanation,
            "explanation_status": existing_status,
        }

    anomalies_collection.update_one(
        {"_id": object_id, "user": user},
        {"$set": {"explanation_status": "generating"}},
    )

    explanation = await asyncio.to_thread(
        generate_explanation, anomaly.get("log", {}), anomaly.get("score")
    )
    explanation_status = "ready" if not explanation.startswith("AI Error:") and explanation != "Model returned empty explanation." else "failed"

    anomalies_collection.update_one(
        {"_id": object_id, "user": user},
        {
            "$set": {
                "explanation": explanation,
                "explanation_status": explanation_status,
            }
        },
    )

    return {
        "explanation": explanation,
        "explanation_status": explanation_status,
    }


# =========================
# 🔑 SHIPPER API KEYS
# =========================

@app.post("/api-keys")
def create_shipper_api_key(data: dict, user=Depends(get_current_user)):
    name = data.get("name") or "log-shipper"
    allowed_sources = data.get("allowed_sources") or []

    if not isinstance(allowed_sources, list):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="allowed_sources must be a list",
        )

    api_key = create_api_key(user, name, allowed_sources)

    return {
        "api_key": api_key,
        "name": name,
        "allowed_sources": allowed_sources,
    }


@app.get("/api-keys")
def list_shipper_api_keys(user=Depends(get_current_user)):
    keys = list(api_keys_collection.find({"user": user}))

    for key in keys:
        key["_id"] = str(key["_id"])
        key.pop("key_hash", None)

    return keys


@app.delete("/api-keys/{key_id}")
def revoke_shipper_api_key(key_id: str, user=Depends(get_current_user)):
    try:
        object_id = ObjectId(key_id)
    except InvalidId:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid API key id",
        )

    result = api_keys_collection.update_one(
        {"_id": object_id, "user": user},
        {"$set": {"revoked": True}},
    )

    if result.matched_count == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="API key not found",
        )

    return {"status": "revoked"}


# =========================
# 🔐 AUTH ROUTES
# =========================

@app.post("/register")
def register(data: dict):
    username = data.get("username")
    password = data.get("password")

    if not username or not password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Username and password are required",
        )

    existing = users_collection.find_one({"username": username})
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="User already exists",
        )

    hashed = hash_password(password)

    users_collection.insert_one({
        "username": username,
        "password": hashed
    })

    return {"status": "user created"}


@app.post("/login")
def login(data: dict):
    username = data.get("username")
    password = data.get("password")

    if not username or not password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Username and password are required",
        )

    user = users_collection.find_one({"username": username})

    if not user or not verify_password(password, user["password"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials",
        )

    token = create_token(username)

    return {"access_token": token}


# =========================
# 🧪 ROOT
# =========================

@app.get("/")
def root():
    return {"message": "System Running"}


# =========================
# 💬 AI CHAT PER ANOMALY
# =========================

@app.get("/anomalies/{anomaly_id}/chat")
def get_chat_history(anomaly_id: str, user=Depends(get_current_user)):
    try:
        object_id = ObjectId(anomaly_id)
    except InvalidId:
        raise HTTPException(status_code=400, detail="Invalid anomaly id")

    anomaly = anomalies_collection.find_one({"_id": object_id, "user": user})
    if not anomaly:
        raise HTTPException(status_code=404, detail="Anomaly not found")

    history_doc = chat_history_collection.find_one({"anomaly_id": object_id})
    return {"messages": history_doc["messages"] if history_doc else []}


@app.post("/anomalies/{anomaly_id}/chat")
async def post_chat_message(anomaly_id: str, data: dict, user=Depends(get_current_user)):
    message = data.get("message")
    if not message:
        raise HTTPException(status_code=400, detail="Message is required")

    try:
        object_id = ObjectId(anomaly_id)
    except InvalidId:
        raise HTTPException(status_code=400, detail="Invalid anomaly id")

    anomaly = anomalies_collection.find_one({"_id": object_id, "user": user})
    if not anomaly:
        raise HTTPException(status_code=404, detail="Anomaly not found")

    history_doc = chat_history_collection.find_one({"anomaly_id": object_id})
    if not history_doc:
        history_doc = {"anomaly_id": object_id, "user": user, "messages": []}

    history = history_doc["messages"]

    ai_reply = await asyncio.to_thread(
        generate_chat_response,
        anomaly.get("log", {}),
        anomaly.get("score"),
        history,
        message,
    )

    history.append({"role": "user", "content": message, "timestamp": datetime.now(timezone.utc).isoformat()})
    history.append({"role": "assistant", "content": ai_reply, "timestamp": datetime.now(timezone.utc).isoformat()})

    chat_history_collection.update_one(
        {"anomaly_id": object_id},
        {"$set": {"user": user, "messages": history}},
        upsert=True
    )

    return {"reply": ai_reply}


# =========================
# 👍👎 FEEDBACK LOOP
# =========================

@app.post("/anomalies/{anomaly_id}/feedback")
def submit_feedback(anomaly_id: str, data: dict, user=Depends(get_current_user)):
    vote = data.get("vote")
    if vote not in ["up", "down"]:
        raise HTTPException(status_code=400, detail="Vote must be 'up' or 'down'")

    try:
        object_id = ObjectId(anomaly_id)
    except InvalidId:
        raise HTTPException(status_code=400, detail="Invalid anomaly id")

    anomaly = anomalies_collection.find_one({"_id": object_id, "user": user})
    if not anomaly:
        raise HTTPException(status_code=404, detail="Anomaly not found")

    anomalies_collection.update_one(
        {"_id": object_id},
        {"$set": {"feedback": vote}}
    )

    source = anomaly.get("log", {}).get("source", "unknown")
    threshold_doc = source_thresholds_collection.find_one({"source": source})
    current_threshold = threshold_doc.get("threshold", -0.35) if threshold_doc else -0.35

    if vote == "down":
        current_threshold -= 0.03
    elif vote == "up":
        current_threshold += 0.01

    current_threshold = max(-0.80, min(current_threshold, -0.20))

    source_thresholds_collection.update_one(
        {"source": source},
        {"$set": {"threshold": current_threshold}},
        upsert=True
    )

    return {"status": "feedback recorded", "new_threshold": current_threshold}


# =========================
# 🚨 AUTO-INCIDENT GROUPING
# =========================

@app.get("/incidents")
def get_incidents(user=Depends(get_current_user)):
    incidents = list(incidents_collection.find({"user": user}).sort("last_seen", -1).limit(50))
    for inc in incidents:
        inc["_id"] = str(inc["_id"])
        inc["anomaly_ids"] = [str(aid) for aid in inc.get("anomaly_ids", [])]
    return incidents
