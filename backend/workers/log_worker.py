from redis_client import r, STREAM_NAME
from services.log_processor import process_log
from services.anomaly_model import detect_anomaly
from database import logs_collection, anomalies_collection, incidents_collection
from datetime import datetime, timezone, timedelta

last_id = "$"

print("Worker started...")

while True:
    messages = r.xread({STREAM_NAME: last_id}, block=0)

    for stream, msgs in messages:
        for msg_id, log in msgs:
            last_id = msg_id

            print("Received log:", log)

            # process
            features = process_log(log)
            pred, score, reasons = detect_anomaly(features, log)

            # store log
            result = logs_collection.insert_one({**log})
            print("Inserted log with ID:", result.inserted_id)

            if pred == -1:
                anomaly = {
                    "log": log,
                    "score": score,
                    "reasons": reasons,
                    "explanation": None,
                    "explanation_status": "not_requested",
                    "user": log.get("user")
                }
                res = anomalies_collection.insert_one(anomaly)
                print(" Anomaly detected:", anomaly)
                print(" Anomaly stored with ID:", res.inserted_id)

                # Auto-Incident Grouping
                source = log.get("source") or "unknown"
                user = log.get("user")
                now = datetime.now(timezone.utc)
                window_start = (now - timedelta(seconds=120)).isoformat()

                incident = incidents_collection.find_one({
                    "user": user,
                    "status": "open",
                    "last_seen": {"$gte": window_start}
                })

                if incident:
                    incidents_collection.update_one(
                        {"_id": incident["_id"]},
                        {
                            "$push": {"anomaly_ids": res.inserted_id},
                            "$addToSet": {"sources": source},
                            "$set": {"last_seen": now.isoformat()},
                            "$inc": {"count": 1}
                        }
                    )
                    print(f" Grouped into existing incident: {incident['_id']}")
                else:
                    inc_res = incidents_collection.insert_one({
                        "user": user,
                        "anomaly_ids": [res.inserted_id],
                        "sources": [source],
                        "first_seen": now.isoformat(),
                        "last_seen": now.isoformat(),
                        "status": "open",
                        "count": 1
                    })
                    print(f" Created new incident: {inc_res.inserted_id}")
            else:
                print("Normal log")
