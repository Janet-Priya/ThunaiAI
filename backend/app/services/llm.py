import json, httpx
from .. import config as C

def chat(messages, json_mode=False, max_tokens=300, temperature=0.5):
    if not C.GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY not set")
    body = {"model": C.LLM_MODEL, "messages": messages, "max_tokens": max_tokens + 500, "temperature": temperature}
    if "gpt-oss" in C.LLM_MODEL:
        body["reasoning_effort"] = "low"
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    r = httpx.post("https://api.groq.com/openai/v1/chat/completions",
                   headers={"Authorization": f"Bearer {C.GROQ_API_KEY}"}, json=body, timeout=40)
    r.raise_for_status()
    return (r.json()["choices"][0]["message"]["content"] or "").strip()

def chat_json(messages):
    try:
        return json.loads(chat(messages, json_mode=True, max_tokens=400, temperature=0.1))
    except Exception:
        return {}
