import requests
import json

OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL_NAME = "phi"


def _safe_serialize(obj):
    """Fallback serializer for types json.dumps can't handle (e.g. ObjectId)."""
    return str(obj)


def generate_explanation(log, score):
    try:
        log_text = json.dumps(log, indent=2, default=_safe_serialize)

        prompt = f"""
You are a cybersecurity and system monitoring assistant.

Analyze this log anomaly.

LOG:
{log_text}

ANOMALY SCORE:
{score}

Explain briefly:
1. What happened
2. Possible cause
3. Suggested action

Keep response concise and technical.
"""

        response = requests.post(
            OLLAMA_URL,
            json={
                "model": MODEL_NAME,
                "prompt": prompt,
                "stream": False
            },
            timeout=120
        )

        print("OLLAMA STATUS:", response.status_code)
        print("OLLAMA RAW RESPONSE:", response.text)

        response.raise_for_status()

        data = response.json()

        explanation = data.get("response", "").strip()

        if not explanation:
            return "Model returned empty explanation."

        return explanation

    except requests.exceptions.Timeout:
        return "AI Error: Ollama request timed out."

    except requests.exceptions.ConnectionError:
        return "AI Error: Cannot connect to Ollama."

    except Exception as e:
        print("GENAI ERROR:", str(e))
        return f"AI Error: {str(e)}"

def generate_chat_response(log, score, history, user_message):
    try:
        log_text = json.dumps(log, indent=2, default=_safe_serialize)
        
        system_prompt = f"""You are a cybersecurity and system monitoring assistant.
You are helping the user debug a log anomaly.
LOG:
{log_text}
ANOMALY SCORE:
{score}
"""
        messages = [{"role": "system", "content": system_prompt}]
        for msg in history:
            messages.append({"role": msg["role"], "content": msg["content"]})
        
        messages.append({"role": "user", "content": user_message})

        response = requests.post(
            "http://localhost:11434/api/chat",
            json={
                "model": MODEL_NAME,
                "messages": messages,
                "stream": False
            },
            timeout=120
        )
        
        response.raise_for_status()
        data = response.json()
        return data.get("message", {}).get("content", "").strip() or "Model returned empty response."
        
    except requests.exceptions.Timeout:
        return "AI Error: Ollama request timed out."
    except requests.exceptions.ConnectionError:
        return "AI Error: Cannot connect to Ollama."
    except Exception as e:
        return f"AI Error: {str(e)}"