# AI Log Monitoring System Operations Guide

This guide covers how to run the application locally, operate the backend services, open the dashboard, create shipper API keys, stream logs from a client machine, and use the OpenTelemetry-compatible ingestion endpoint.

## System Components

- **FastAPI backend**: exposes auth, log ingestion, live stream, anomaly APIs, GenAI explanations, API key management, and OTLP-style ingestion.
- **Redis**: receives raw logs through a Redis Stream named `log_stream`.
- **Worker**: reads Redis Stream entries, stores logs, detects anomalies, and saves anomaly records.
- **MongoDB**: stores users, logs, anomalies, and shipper API keys.
- **Ollama/Mistral**: generates explanations only when the user clicks `Explain`.
- **Static frontend**: dashboard UI in `frontend/index.html`.
- **Log shipper**: `backend/log_shipper.py`, a small file-tailing client for sending logs into the backend.

## Prerequisites

Install or run these locally:

- Python 3.10+
- MongoDB on `mongodb://localhost:27017/`
- Redis on `localhost:6379`
- Ollama, only if you want GenAI explanations
- Mistral model in Ollama:

```powershell
ollama pull mistral
```

The app can ingest and detect anomalies without Ollama. Only explanation generation depends on it.

## Backend Setup

From the project root:

```powershell
cd C:\Users\sachi\Desktop\log-anomaly-system
```

Create a fresh virtual environment. The checked-in `backend\venv` may not be portable across machines, so prefer recreating it:

```powershell
python -m venv backend\.venv
backend\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
```

Create your local environment config:

```powershell
Copy-Item backend\.env.example backend\.env
```

Set a real JWT secret in `backend\.env`:

```text
JWT_SECRET=replace-with-a-long-random-secret
MONGO_URI=mongodb://localhost:27017/
REDIS_HOST=localhost
REDIS_PORT=6379
HUGGINGFACE_API_KEY=
```

The code reads environment variables. If you use PowerShell instead of a `.env` loader, set them before starting the backend:

```powershell
$env:JWT_SECRET = "replace-with-a-long-random-secret"
$env:MONGO_URI = "mongodb://localhost:27017/"
$env:REDIS_HOST = "localhost"
$env:REDIS_PORT = "6379"
```

## Start Required Services

Start MongoDB and Redis using your preferred local installation.

Example Redis check:

```powershell
redis-cli ping
```

Expected:

```text
PONG
```

Example MongoDB check:

```powershell
mongosh
```

If you use Docker, run equivalent MongoDB and Redis containers before starting the backend.

## Run The Backend API

From the project root, with the venv activated:

```powershell
uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

Health check:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/
```

Expected:

```json
{"message":"System Running"}
```

## Run The Worker

Open a second PowerShell terminal, activate the same venv, and run:

```powershell
cd C:\Users\sachi\Desktop\log-anomaly-system
backend\.venv\Scripts\Activate.ps1
python backend\workers\log_worker.py
```

Expected output:

```text
Worker started...
```

Keep this worker running. It reads Redis Stream logs, stores them in MongoDB, and writes anomalies.

## Run Ollama For Explanations

In a separate terminal:

```powershell
ollama serve
```

Make sure Mistral is installed:

```powershell
ollama list
```

Explanations are generated only when a dashboard user clicks `Explain` on an anomaly card.

## Open The Dashboard

Open:

```text
C:\Users\sachi\Desktop\log-anomaly-system\frontend\index.html
```

In the dashboard:

1. Register a user.
2. Log in.
3. Create a shipper API key from the dashboard header.
4. Copy the generated key.
5. Run a log shipper or send logs with an API client.

The dashboard shows:

- live streamed logs
- total anomalies
- high severity count
- active sources
- live buffer count
- anomalies by source chart
- severity mix chart
- anomaly timeline chart
- anomaly cards with on-demand GenAI explanation buttons

## Create A Shipper API Key

In the dashboard after login:

1. Enter a key name, for example `local-app`.
2. Click `Create Key`.
3. Copy the generated `lm_live_...` key.

The key is shown once. Store it somewhere safe for the shipper process.

API equivalent:

```powershell
$token = "paste-login-jwt"

Invoke-RestMethod `
  -Method Post `
  -Uri http://127.0.0.1:8000/api-keys `
  -Headers @{ Authorization = "Bearer $token" } `
  -ContentType "application/json" `
  -Body '{"name":"local-app","allowed_sources":[]}'
```

Use `allowed_sources` to restrict a key to specific source names:

```json
{
  "name": "payment-service",
  "allowed_sources": ["payment-service"]
}
```

## Stream Logs From A Client File

Set the API key:

```powershell
$env:LOG_MONITOR_API_KEY = "lm_live_paste-key-here"
```

Tail a log file and send only new lines:

```powershell
python backend\log_shipper.py --file C:\path\to\app.log --source my-service
```

Send existing lines first, then follow new lines:

```powershell
python backend\log_shipper.py --file C:\path\to\app.log --source my-service --from-start
```

Useful options:

```powershell
python backend\log_shipper.py --help
```

The shipper:

- detects common levels like `ERROR`, `WARN`, `INFO`, `DEBUG`
- sends logs to `POST /log`
- authenticates with `X-API-Key`
- includes source, host, path, level, and message fields

## Send A Single Log Manually

```powershell
$apiKey = "lm_live_paste-key-here"

Invoke-RestMethod `
  -Method Post `
  -Uri http://127.0.0.1:8000/log `
  -Headers @{ "X-API-Key" = $apiKey } `
  -ContentType "application/json" `
  -Body '{
    "level": "ERROR",
    "source": "manual-test",
    "message": "Database timeout while opening connection"
  }'
```

Then watch:

- backend terminal for request logs
- worker terminal for `Received log`
- dashboard live logs panel
- dashboard anomalies panel

## OpenTelemetry-Compatible Ingestion

The backend accepts OTLP-style JSON at:

```text
POST /v1/logs
```

Example:

```powershell
$apiKey = "lm_live_paste-key-here"

$body = @'
{
  "resourceLogs": [
    {
      "resource": {
        "attributes": [
          {"key": "service.name", "value": {"stringValue": "checkout-service"}},
          {"key": "host.name", "value": {"stringValue": "dev-machine"}}
        ]
      },
      "scopeLogs": [
        {
          "logRecords": [
            {
              "timeUnixNano": "1714960000000000000",
              "severityText": "ERROR",
              "body": {"stringValue": "Payment provider timeout"},
              "attributes": [
                {"key": "route", "value": {"stringValue": "/checkout"}}
              ]
            }
          ]
        }
      ]
    }
  ]
}
'@

Invoke-RestMethod `
  -Method Post `
  -Uri http://127.0.0.1:8000/v1/logs `
  -Headers @{ "X-API-Key" = $apiKey } `
  -ContentType "application/json" `
  -Body $body
```

Expected response:

```json
{"status":"logs ingested","count":1}
```

## Anomaly Detection Behavior

The detector is rule/statistical rather than trained on dummy data. It considers:

- `ERROR`, `CRITICAL`, and `FATAL` levels
- suspicious terms such as `timeout`, `exception`, `failed`, `fatal`, `crash`
- repeated recent errors per source
- unusually long messages compared with a rolling per-source baseline
- off-hours errors

Anomalies store a `score` and `reasons` list in MongoDB.

## GenAI Explanations

Explanations are generated on demand:

1. An anomaly appears immediately after detection.
2. Click `Explain` on the anomaly card.
3. Backend calls Ollama Mistral.
4. The explanation is saved and shown in the card.

If Ollama is unavailable, the card shows a failure message and you can retry later.

## Useful API Endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/` | Health check |
| `POST` | `/register` | Create dashboard user |
| `POST` | `/login` | Get login JWT |
| `POST` | `/log` | Ingest one log with JWT or API key |
| `POST` | `/v1/logs` | Ingest OTLP-style logs |
| `GET` | `/logs/stream/sse?token=...` | Live log stream for dashboard |
| `GET` | `/anomalies` | List user anomalies |
| `POST` | `/anomalies/{id}/explain` | Generate explanation on demand |
| `POST` | `/api-keys` | Create shipper API key |
| `GET` | `/api-keys` | List shipper API keys |
| `DELETE` | `/api-keys/{id}` | Revoke shipper API key |

## Troubleshooting

### Dashboard shows no live logs

- Confirm backend is running on `http://127.0.0.1:8000`.
- Confirm Redis is running.
- Confirm the shipper prints `sent`.
- Confirm the dashboard user owns the API key used by the shipper.
- Hard refresh the browser after frontend changes.

### Logs arrive but no anomalies appear

- Confirm the worker is running.
- Send a clear error log:

```text
ERROR fatal timeout exception while connecting to database
```

- Check worker terminal output.

### `Invalid API key`

- Generate a new key from the logged-in dashboard.
- Make sure the shipper uses `LOG_MONITOR_API_KEY`, not the dashboard JWT.
- If `allowed_sources` was set, make sure `--source` matches one of those values.

### Explanations are slow

This is expected with local Ollama/Mistral. Detection is not blocked. Click `Explain` only for anomalies that need analysis.

### WebSocket warning in Uvicorn

The dashboard uses SSE at `/logs/stream/sse`, so WebSocket support is not required. Installing `uvicorn[standard]` still enables WebSocket support for the optional `/logs/stream` route.

### Python dependency errors

Recreate the venv and install requirements:

```powershell
python -m venv backend\.venv
backend\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
```

## Recommended Startup Order

1. Start MongoDB.
2. Start Redis.
3. Start Ollama, optional for explanations.
4. Start FastAPI backend.
5. Start worker.
6. Open dashboard and log in.
7. Create shipper API key.
8. Start log shipper.

