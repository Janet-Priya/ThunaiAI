"""Voice-driven legacy message flow.

A small state machine, driven from the normal Talk turn:
  idle -> recipient -> when -> record -> confirm -> saved

Rules enforced here (not left to the model):
  * Nothing is saved until the patient says yes after hearing the details read back.
  * Only her own recording (or her own typed words) is stored. The assistant never writes the message.
  * "If I cannot be reached" is explained, and is delivered only through the two-person safeguard.
  * Distressing words inside the message itself never interrupt it; they quietly notify the care team instead.
"""
import datetime, json, os, re, secrets, shutil, uuid
from . import llm, memory
from .. import config as C, db

FLOW: dict = {"state": "idle"}

START_EN = re.compile(r"\b(record|leave|make|create|write|say|send)\b[^.?!]{0,40}\b(message|letter|voice ?note)\b|\bmessage for (my|her|him|them)\b|\blegacy message\b", re.I)
CANCEL_EN = re.compile(r"\b(cancel|stop|never ?mind|forget it|not now|leave it)\b", re.I)
YES_EN = re.compile(r"\b(yes|yeah|yep|yup|ok|okay|correct|right|sure|keep|save|fine|good)\b", re.I)
NO_EN = re.compile(r"\b(no|nope|not|wrong|change|redo|again|incorrect)\b", re.I)
YES_TA = ("ஆம்", "ஆமாம்", "சரி", "சரிதான்", "வைத்துக்கொள்")
NO_TA = ("இல்லை", "வேண்டாம்", "தவறு", "மாற்று")
CANCEL_TA = ("நிறுத்து", "வேண்டாம் விடு", "இப்போது வேண்டாம்")

STEPS = ["recipient", "when", "record", "confirm"]


def active() -> bool:
    return FLOW.get("state", "idle") != "idle"


def is_start(heard: str, en: str) -> bool:
    if START_EN.search(en or ""):
        return True
    t = heard or ""
    return ("செய்தி" in t or "மெசேஜ்" in t or "குரல் பதிவு" in t) and any(k in t for k in ("பதிவு", "ரெக்கார்ட்", "சொல்ல", "விட்டு", "அனுப்ப"))


def reset(delete_draft=True):
    p = FLOW.get("draft_path")
    if delete_draft and p and os.path.exists(p):
        os.remove(p)
    FLOW.clear(); FLOW["state"] = "idle"


def view() -> dict:
    """Safe-to-send description of the flow for the UI."""
    return {"state": FLOW.get("state", "idle"), "steps": STEPS, "recipient": FLOW.get("recipient"),
            "trigger_type": FLOW.get("trigger_type"), "trigger_value": FLOW.get("trigger_value"),
            "transcript": FLOW.get("transcript"), "has_audio": bool(FLOW.get("draft_path")),
            "expect_message": FLOW.get("state") == "record"}


def when_phrase(tt: str, tv: str) -> str:
    if tt == "absence":
        return "only if you cannot be reached, after check-ins, and when two people you trust have both confirmed"
    if tt == "date":
        return f"on {tv}"
    return f"on the occasion: {tv}"


def _json(prompt: str, text: str) -> dict:
    return llm.chat_json([{"role": "system", "content": prompt}, {"role": "user", "content": text}]) or {}


def parse_recipient(en: str) -> str:
    known = sorted({f"{b} (her {r.lower().replace('_', ' ')})" for r, b in memory._edges_from_patient() if r.upper() in ("DAUGHTER","SON","HUSBAND","WIFE","MOTHER","FATHER","SIBLING","GRANDCHILD","FRIEND","DOCTOR")})
    j = _json('Return JSON {"recipient":"..."}: who the patient wants to leave a message for. '
              'If she gives a name, return that name exactly as she said it, even if it is not in the known list. '
              'If she describes the person by role only (my daughter, my son...), return that role, unless it clearly matches exactly one of these known people, '
              'in which case return that person\'s name: ' + (", ".join(known) or "none") + '. '
              'Return an empty string only if she named nobody and gave no role. Never invent a name.', en)
    name = str(j.get("recipient", "")).strip()[:60]
    if not name:
        words = re.findall(r"[^\W\d_]+", en or "")
        if 1 <= len(words) <= 3:                      # a bare reply like "Sundaram" or "my son"
            name = " ".join(words)
    return name


def parse_when(en: str) -> tuple[str, str]:
    today = datetime.date.today().isoformat()
    j = _json(f'Today is {today}. Return JSON {{"type":"date|event|absence|unknown","value":""}}. '
              '"date" = a specific calendar day (value as YYYY-MM-DD; if no year is given, use the next future occurrence). '
              '"event" = an occasion such as a wedding day, birthday or first grandchild (value = short phrase). '
              '"absence" = if something happens to her / if she cannot be reached / after she is gone. '
              '"unknown" if unclear. Never guess a date she did not say.', en)
    tt = j.get("type", "unknown")
    tv = str(j.get("value", "")).strip()[:80]
    if tt == "date" and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", tv):
        tt = "unknown"
    if tt == "event" and not tv:
        tt = "unknown"
    return (tt if tt in ("date", "event", "absence") else "unknown"), tv


def yes_no(heard: str, en: str) -> str:
    h, e = heard or "", en or ""
    # check "no" first so "not right" is not read as a yes
    if NO_EN.search(e) or any(k in h for k in NO_TA):
        return "no"
    if YES_EN.search(e) or any(k in h for k in YES_TA):
        return "yes"
    return "unclear"


def save(recipient: str, trigger_type: str, trigger_value: str, audio_src: str | None, transcript: str, contact: str = "") -> str:
    mid = uuid.uuid4().hex[:10]
    path = ""
    if audio_src:
        path = os.path.join(C.MEDIA, "legacy", f"{mid}.webm")
        shutil.move(audio_src, path)
    c = db.conn()
    c.execute("INSERT INTO legacy VALUES(?,?,?,?,?,?,?,?,?,?)",
              (mid, recipient, contact, path, transcript, trigger_type, trigger_value, "scheduled",
               secrets.token_urlsafe(16), datetime.datetime.now().isoformat(timespec="seconds")))
    c.commit(); c.close()
    return mid


def handle(heard: str, en: str, raw: bytes | None, crisis_hit: bool) -> dict:
    """Advance the flow by one patient turn. Returns {reply_en, saved(bool), alert(optional str)}."""
    st = FLOW.get("state", "idle")
    out = {"reply_en": "", "saved": False, "alert": None}

    # ---- start ----
    if st == "idle":
        FLOW.clear(); FLOW["state"] = "recipient"
        out["reply_en"] = "Of course. This is just for you and the people you love, and you stay in control. Who is this message for?"
        return out

    # ---- cancel (not inside the message itself, nor while confirming) ----
    if st in ("recipient", "when") and (CANCEL_EN.search(en or "") or any(k in (heard or "") for k in CANCEL_TA)):
        reset()
        out["reply_en"] = "That is fine. Nothing was saved. We can do this whenever you like."
        return out

    if st == "recipient":
        name = parse_recipient(en)
        if not name:
            out["reply_en"] = "Sorry, I did not catch who it is for. Could you tell me their name, or who they are to you?"
            return out
        FLOW["recipient"] = name; FLOW["state"] = "when"
        out["reply_en"] = f"A message for {name}. When should they receive it? It can be on a day, on an occasion such as a wedding day, or only if something happens to you."
        return out

    if st == "when":
        tt, tv = parse_when(en)
        if tt == "unknown":
            out["reply_en"] = "Sorry, I was not sure about the timing. You can give me a date, an occasion like a wedding day, or say only if something happens to you."
            return out
        FLOW["trigger_type"], FLOW["trigger_value"], FLOW["state"] = tt, tv, "record"
        extra = (" That one is only ever sent after check-ins and when two people you trust both confirm, never just because you have been quiet."
                 if tt == "absence" else "")
        out["reply_en"] = f"Thank you.{extra} Now tap the circle and say your message in your own words, or type it. Take your time, and tap again when you are done."
        return out

    if st == "record":
        # This turn IS the message. No safety interruption; no rewriting.
        if not (heard or "").strip():
            out["reply_en"] = "I could not hear anything. Please tap the circle and try again, or type your message."
            return out
        draft = os.path.join(C.MEDIA, "legacy", "draft.webm")
        if raw:
            with open(draft, "wb") as f:
                f.write(raw)
            FLOW["draft_path"] = draft
        else:
            FLOW["draft_path"] = None
        FLOW["transcript"] = heard.strip(); FLOW["state"] = "confirm"
        if crisis_hit:
            out["alert"] = "A legacy message contains distressing language. The care team may wish to check in gently."
        who = FLOW["recipient"]
        ph = {"absence": "Delivered only if you cannot be reached, after check-ins, and when two people you trust both confirm.",
              "date": f"Delivered on {FLOW['trigger_value']}.",
              "event": f"Delivered on this occasion: {FLOW['trigger_value']}."}[FLOW["trigger_type"]]
        # Short, simple fragments so machine translation keeps the meaning. The card on screen is the exact record.
        out["reply_en"] = f"Thank you. Please check the details on the screen. Message for {who}. {ph} Shall I keep it?"
        return out

    if st == "confirm":
        if CANCEL_EN.search(en or "") or any(k in (heard or "") for k in CANCEL_TA):
            reset()
            out["reply_en"] = "That is fine. Nothing was kept."
            return out
        yn = yes_no(heard, en)
        if yn == "yes":
            save(FLOW["recipient"], FLOW["trigger_type"], FLOW["trigger_value"], FLOW.get("draft_path"), FLOW.get("transcript", ""))
            reset(delete_draft=False)
            out["saved"] = True
            out["reply_en"] = "It is saved. You can listen to it, change it or delete it any time in Messages."
            return out
        if yn == "no":
            reset()
            FLOW["state"] = "recipient"
            out["reply_en"] = "That is fine, nothing was kept. Let us start again. Who is this message for?"
            return out
        out["reply_en"] = "Sorry, I was not sure. Shall I keep this message? Please say yes or no."
        return out

    reset()
    out["reply_en"] = "Let us start again. Who is this message for?"
    return out
