# AI Log Monitoring System

A self-hosted, lightweight AI log monitoring system designed for real-time log streaming, anomaly detection, and interactive GenAI debugging. 

This project aims to provide developers and operations teams with a powerful, privacy-first alternative to cloud-based observability platforms by leveraging local LLMs (Ollama) and intelligent anomaly grouping, all without the heavy computational overhead of complex background ML pipelines.

---

## 🌟 Key Features

*   **Real-time Log Streaming:** Ingest logs seamlessly via a Redis stream pipeline and visualize them instantly using Server-Sent Events (SSE).
*   **Adaptive Anomaly Detection:** Detect unusual log patterns based on scoring models.
*   **Multi-turn Contextual AI Chat:** When an anomaly occurs, open a dedicated chat panel to speak directly with an Ollama-powered local GenAI model (`phi`) to debug the issue step-by-step.
*   **Feedback Loop (👍/👎):** Provide feedback on detected anomalies. The system automatically adjusts detection thresholds per log source in real-time based on your votes.
*   **Auto-Incident Grouping:** Automatically cluster bursts of anomalies occurring within a narrow time window (120s) for a specific user into a single "Incident" to reduce alert fatigue.
*   **Premium Single-Page Dashboard:** A responsive, glassmorphism-inspired UI featuring a sidebar layout, live charting (Chart.js), and separate views for Overview, Streaming, Anomalies, and Settings.

---

## 🏗 Architecture & Tech Stack

### Backend
*   **FastAPI:** High-performance async API server handling authentication, SSE streaming, and REST endpoints.
*   **Redis:** High-throughput in-memory message broker used to decouple log ingestion from anomaly processing.
*   **MongoDB:** NoSQL database for persisting users, API keys, anomalies, chat histories, source thresholds, and incidents.
*   **Python Worker:** A standalone background process (`workers/log_worker.py`) that consumes logs from Redis, detects anomalies, and handles the auto-incident grouping logic.
*   **Ollama:** Local GenAI engine used for contextual explanations and chat. Runs entirely on your hardware for data privacy.

### Frontend
*   **Vanilla HTML/JS/CSS:** Lightweight, fast, and dependency-free frontend implementation.
*   **Chart.js:** For visualizing anomaly timelines, source distribution, and severity mix.

---

## 🚀 Getting Started

### Prerequisites
1.  **Docker:** For running Redis and MongoDB locally.
2.  **Python 3.11+:** For running the backend server and workers.
3.  **Ollama:** Installed locally with the `phi` model pulled (`ollama run phi`).

### 1. Start Infrastructure
Run Redis and MongoDB using Docker:
```bash
docker run -d -p 6379:6379 --name redis-server redis
docker run -d -p 27017:27017 --name mongo-server mongo
```

### 2. Setup Backend Environment
Navigate to the `backend` directory, create a virtual environment, and install dependencies:
```bash
cd backend
python -m venv venv
.\venv\Scripts\activate  # On Windows
pip install -r requirements.txt
```

Set up your environment variables by copying the example file:
```bash
cp .env.example .env
```

### 3. Run the System
You need to run the FastAPI server and the Log Worker process simultaneously. 

**Terminal 1 (FastAPI Server):**
```bash
cd backend
.\venv\Scripts\activate
uvicorn main:app --reload
```

**Terminal 2 (Log Worker):**
```bash
cd backend
.\venv\Scripts\activate
python -m workers.log_worker
```

### 4. Access the Dashboard
Open the frontend application directly in your browser by opening:
```text
frontend/index.html
```

Create a new account from the landing page to access the main dashboard.

---

## 📡 Shipping Logs
To send logs to your new system:
1. Navigate to the **Settings** view in your dashboard.
2. Generate a new **Log Shipper API Key**.
3. Use the provided Python script `backend/log_shipper.py` to stream logs. Update the `API_KEY` variable in the script with your newly generated token.
4. Run the script: `python log_shipper.py`

---

## 📖 Additional Documentation
For more detailed information regarding the setup, deployment, and day-to-day operation of this system, please refer to [OPERATIONS.md](OPERATIONS.md).
