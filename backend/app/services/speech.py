import io, re, httpx, edge_tts
from .. import config as C

TAMIL = re.compile(r"[஀-௿]")

def is_tamil(text: str, lang: str = "") -> bool:
    return bool(TAMIL.search(text)) or lang.lower().startswith(("ta", "tamil"))

# Domain vocabulary nudges Whisper toward words a patient actually says (Tamil, English and mixed).
HINT = ("வணக்கம். கீமோ, கீமோதெரபி, டாக்டர், மருந்து, மாத்திரை, முடி கொட்டுது, புருஷன், பொண்ணு, பையன், கல்யாணம், பயமா இருக்கு. "
        "chemo, doctor, hair fall, husband, daughter, wedding, scared, pain, tablets.")

import re as _re
def _clean(t: str) -> str:
    return _re.sub(r"\s+", " ", _re.sub(r"<\|[^|>]*\|>", "", t or "")).strip()

def _stt_once(audio: bytes, filename: str, mime: str, language: str = ""):

    if not C.GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY not set")
    r = httpx.post("https://api.groq.com/openai/v1/audio/transcriptions",
                   headers={"Authorization": f"Bearer {C.GROQ_API_KEY}"},
                   files={"file": (filename, audio, mime or "audio/webm")},
                   data={"model": "whisper-large-v3", "response_format": "verbose_json", "temperature": "0", "prompt": HINT, **({"language": language} if language else {})},
                   timeout=60)
    r.raise_for_status()
    j = r.json()
    text = _clean(j.get("text"))
    segs = j.get("segments") or []
    avg = sum(s.get("avg_logprob", 0) for s in segs) / len(segs) if segs else -2
    no_speech = max((s.get("no_speech_prob", 0) for s in segs), default=1)
    confident = bool(text) and avg > -1.0 and no_speech < 0.6
    return text, j.get("language", ""), confident, avg


def stt(audio: bytes, filename: str = "a.webm", mime: str = "audio/webm"):
    """Returns (text, lang, confident). Retries a low-confidence result up to twice and keeps the best."""
    best = None
    for _ in range(3):
        text, lang, ok, avg = _stt_once(audio, filename, mime)
        if lang.lower() not in ("tamil", "ta", "english", "en", ""):
            # Whisper sometimes labels accented Tamil/Tanglish as Hindi etc. Our users speak Tamil or English,
            # so re-read it as Tamil instead of accepting a Devanagari transcript.
            text, lang, ok, avg = _stt_once(audio, filename, mime, "ta")
        if best is None or (ok, avg) > (best[2], best[3]):
            best = (text, lang, ok, avg)
        if ok:
            break
    return best[0], best[1], best[2]

def _chunks(text: str, n: int = 800):
    parts, cur = [], ""
    for sent in _re.split(r"(?<=[.?!।])\s+", text):
        if cur and len(cur) + len(sent) > n:
            parts.append(cur); cur = ""
        cur = (cur + " " + sent).strip()
    if cur:
        parts.append(cur)
    return [x[i:i + n] for x in parts for i in range(0, len(x), n)]

def translate(text: str, src: str, tgt: str) -> str:
    """src/tgt: 'ta' or 'en'. Sarvam (chunked) if key set; on any failure, the Groq LLM."""
    if not text or src == tgt:
        return text
    codes = {"ta": "ta-IN", "en": "en-IN"}
    if C.SARVAM_API_KEY:
        try:
            out = []
            for part in _chunks(text):
                r = httpx.post("https://api.sarvam.ai/translate",
                               headers={"api-subscription-key": C.SARVAM_API_KEY},
                               json={"input": part, "source_language_code": codes[src],
                                     "target_language_code": codes[tgt], "model": "mayura:v1",
                                     "mode": "formal", "enable_preprocessing": True}, timeout=30)
                r.raise_for_status()
                out.append(r.json()["translated_text"])
            return " ".join(out)
        except Exception:
            pass
    from .llm import chat
    names = {"ta": "Tamil", "en": "English"}
    return chat([{"role": "system", "content": f"Translate from {names[src]} to {names[tgt]}. Output only the translation. Keep personal names unchanged. Keep it simple and warm."},
                 {"role": "user", "content": text}], temperature=0.1)

def to_tamil(text_en: str) -> str:
    """English reply to Tamil. If the translator leaves a stray English word that was not in the source
    (e.g. a glitch like 'aspire'), retry once with the LLM translator and prefer the cleaner result."""
    ta = translate(text_en, "en", "ta")
    src = {w.lower() for w in _re.findall(r"[A-Za-z]+", text_en)}
    def stray(t): return [w for w in _re.findall(r"[A-Za-z]{2,}", t) if w.lower() not in src]
    if stray(ta):
        try:
            from .llm import chat
            alt = chat([{"role": "system", "content": "Translate from English to Tamil. Output only the Tamil translation, in natural, warm, simple Tamil. Keep personal names unchanged. Do not leave any English words except names."},
                        {"role": "user", "content": text_en}], temperature=0.1)
            if alt and len(stray(alt)) < len(stray(ta)):
                ta = alt
        except Exception:
            pass
    return ta

async def tts(text: str, tamil: bool) -> bytes:
    voice = "ta-IN-PallaviNeural" if tamil else "en-IN-NeerjaNeural"
    buf = io.BytesIO()
    async for ch in edge_tts.Communicate(text, voice, rate="-8%").stream():
        if ch["type"] == "audio":
            buf.write(ch["data"])
    return buf.getvalue()
