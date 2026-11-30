import os, uuid, datetime, secrets
from fastapi import FastAPI, UploadFile, File, Form, BackgroundTasks, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from apscheduler.schedulers.background import BackgroundScheduler
from . import config as C, db, seed
from .services import speech, llm, safety, memory, extract, legacyflow

app = FastAPI(title="CompanionAI")
sched = BackgroundScheduler()
FRONT = os.path.join(C.BASE, "frontend")
if not os.path.isdir(FRONT):
    FRONT = os.path.join(C.BASE, "..", "frontend")

SYSTEM = """You are a warm, calm companion for {name}, a cancer patient at home. Reply in 2 short, gentle sentences in simple words.
Rules: never give medical advice, diagnosis, dosing or treatment guidance; for medical questions say to ask her doctor or care team.
Never invent memories: only mention things listed under MEMORIES or KNOWN FACTS. If unsure, ask gently.
If she sounds distressed, be caring and suggest a trusted person or her care team. Do not use medical jargon."""

@app.on_event("startup")
def startup():
    os.makedirs(os.path.join(C.MEDIA, "replies"), exist_ok=True)
    os.makedirs(os.path.join(C.MEDIA, "legacy"), exist_ok=True)
    os.makedirs(C.DATA, exist_ok=True)
    db.init()
    try:
        seed.run()
    except Exception as e:
        print("seed warning:", e)
    sched.add_job(release_due_dates, "interval", minutes=1, id="due")
    sched.start()

def log_alert(kind, detail):
    c = db.conn(); c.execute("INSERT INTO alerts(ts,kind,detail) VALUES(?,?,?)",
                             (datetime.datetime.now().isoformat(timespec="seconds"), kind, detail)); c.commit(); c.close()

def touch_seen():
    c = db.conn(); c.execute("UPDATE absence SET last_seen=?, level=0", (datetime.datetime.now().isoformat(),)); c.commit(); c.close()

@app.post("/api/turn")
async def turn(bg: BackgroundTasks, audio: UploadFile = File(None), text: str = Form(None), lang_hint: str = Form("")):
    if not C.GROQ_API_KEY:
        raise HTTPException(503, "key not set: add GROQ_API_KEY to .env to enable voice conversation")
    touch_seen()
    raw = None
    if audio is not None:
        raw = await audio.read()
        try:
            heard, lang, ok = speech.stt(raw, audio.filename or "a.webm")
        except Exception as e:
            raise HTTPException(502, f"Speech service error: {e}")
    else:
        heard, lang, ok = (text or "").strip(), lang_hint, True
    tamil = speech.is_tamil(heard, lang)
    in_record = legacyflow.FLOW.get("state") == "record"      # this turn is the patient's message itself
    if not heard or (not ok and not in_record):
        if in_record and not heard:
            pass                                               # the flow will ask her to try again
        else:
            return await reply_payload(heard, safety.UNCLEAR_TA if tamil else safety.UNCLEAR_EN, tamil, status="unclear")
    try:
        en = speech.translate(heard, "ta", "en") if tamil else heard
    except Exception:
        en = ""   # keyword safety checks still run on the original text
    crisis_hit = safety.crisis(heard, en)
    if crisis_hit and not in_record:
        log_alert("crisis", (en or heard)[:200])
        bg.add_task(extract.run, en or heard, heard, "ta" if tamil else "en")
        return await reply_payload(heard, safety.CRISIS_TA_REPLY if tamil else safety.CRISIS_EN_REPLY, tamil, status="crisis")
    starting = (not legacyflow.active()) and legacyflow.is_start(heard, en)
    if not legacyflow.active() and not starting and safety.medical_question(heard, en):
        return await reply_payload(heard, safety.REDIRECT_TA if tamil else safety.REDIRECT_EN, tamil, status="medical_redirect")
    if not en and not in_record:
        raise HTTPException(502, "Translation service unavailable")

    # ---- voice-driven legacy message flow ----
    if legacyflow.active() or starting:
        try:
            r = legacyflow.handle(heard, en, raw, crisis_hit)
        except Exception as e:
            legacyflow.reset(); raise HTTPException(502, f"Language service error: {e}")
        if r["alert"]:
            log_alert("legacy_distress", r["alert"])
        try:
            reply = speech.translate(r["reply_en"], "en", "ta") if tamil else r["reply_en"]
        except Exception:
            reply = r["reply_en"]
        return await reply_payload(heard, reply, tamil, status="legacy_saved" if r["saved"] else "legacy",
                                   english=en, extra={"flow": legacyflow.view(), "saved": r["saved"]})

    mems = memory.recall(en)
    facts = memory.graph_facts()
    ctx = "MEMORIES:\n" + "\n".join(f"- ({m['date']}) {m['text']}" for m in mems) if mems else "MEMORIES: none relevant"
    ctx += "\nKNOWN FACTS:\n" + "\n".join(f"- {f}" for f in facts)
    try:
        reply_en = llm.chat([{"role": "system", "content": SYSTEM.replace("{name}", memory.patient_name()) + "\n\n" + ctx}, {"role": "user", "content": en}], max_tokens=120)
    except Exception as e:
        raise HTTPException(502, f"LLM error: {e}")
    if not safety.output_ok(reply_en):
        reply_en = safety.REDIRECT_EN
    bg.add_task(extract.run, en, heard, "ta" if tamil else "en")
    try:
        reply = speech.translate(reply_en, "en", "ta") if tamil else reply_en
    except Exception as e:
        raise HTTPException(502, f"Translation error: {e}")
    return await reply_payload(heard, reply, tamil, status="ok", english=en, memories=[m["text"] for m in mems])

async def reply_payload(heard, reply, tamil, status, english="", memories=None, extra=None):
    audio_bytes = await speech.tts(reply, tamil)
    name = f"{uuid.uuid4().hex}.mp3"
    with open(os.path.join(C.MEDIA, "replies", name), "wb") as f:
        f.write(audio_bytes)
    return {"heard": heard, "reply": reply, "audio_url": f"/media/replies/{name}", "status": status,
            "language": "ta" if tamil else "en", "english": english, "memories": memories or [], **(extra or {})}

# ---------- legacy ----------
@app.post("/api/legacy")
async def legacy_create(recipient: str = Form(...), contact: str = Form(""), trigger_type: str = Form(...),
                        trigger_value: str = Form(""), confirmed: str = Form("false"), audio: UploadFile = File(None),
                        message_text: str = Form("")):
    if confirmed != "true":
        raise HTTPException(400, "Patient must confirm before saving")
    if trigger_type not in ("date", "event", "absence"):
        raise HTTPException(400, "bad trigger type")
    message_text = (message_text or "").strip()
    if audio is None and not message_text:
        raise HTTPException(400, "Record a message or write one")
    mid = uuid.uuid4().hex[:10]
    if audio is not None:
        path = os.path.join(C.MEDIA, "legacy", f"{mid}.webm")
        raw = await audio.read()
        open(path, "wb").write(raw)
        try:
            text, lang, _ = speech.stt(raw)
        except Exception:
            text = ""
    else:
        path, text = "", message_text   # written by the patient; delivered as text, never synthesised
    c = db.conn()
    c.execute("INSERT INTO legacy VALUES(?,?,?,?,?,?,?,?,?,?)", (mid, recipient, contact, path, text, trigger_type, trigger_value,
              "scheduled", secrets.token_urlsafe(16), datetime.datetime.now().isoformat(timespec="seconds")))
    c.commit(); c.close()
    return {"id": mid, "transcript": text}

@app.get("/api/legacy")
def legacy_list():
    c = db.conn()
    rows = [dict(r) for r in c.execute("SELECT id,recipient,contact,transcript,trigger_type,trigger_value,status,token,(audio_path!='') AS has_audio FROM legacy ORDER BY created DESC")]
    c.close(); return rows

@app.patch("/api/legacy/{mid}")
def legacy_edit(mid: str, recipient: str = Form(None), trigger_type: str = Form(None), trigger_value: str = Form(None)):
    c = db.conn()
    for col, v in (("recipient", recipient), ("trigger_type", trigger_type), ("trigger_value", trigger_value)):
        if v is not None:
            c.execute(f"UPDATE legacy SET {col}=? WHERE id=? AND status!='delivered'", (v, mid))
    c.commit(); c.close(); return {"ok": True}

@app.delete("/api/legacy/{mid}")
def legacy_delete(mid: str):
    c = db.conn()
    r = c.execute("SELECT audio_path FROM legacy WHERE id=?", (mid,)).fetchone()
    if r and r["audio_path"] and os.path.exists(r["audio_path"]): os.remove(r["audio_path"])
    c.execute("DELETE FROM legacy WHERE id=?", (mid,)); c.commit(); c.close(); return {"ok": True}

def deliver(mid):
    c = db.conn(); c.execute("UPDATE legacy SET status='delivered' WHERE id=?", (mid,)); c.commit(); c.close()
    log_alert("legacy_delivered", f"Message {mid} released (recorded audio only)")

def release_due_dates():
    today = datetime.date.today().isoformat()
    c = db.conn()
    due = [r["id"] for r in c.execute("SELECT id FROM legacy WHERE status='scheduled' AND trigger_type='date' AND trigger_value<=?", (today,))]
    c.close()
    for m in due: deliver(m)

@app.post("/api/legacy/{mid}/release-now")
def legacy_release_now(mid: str):
    """Demo helper for date/event triggers."""
    deliver(mid); return {"ok": True}

@app.get("/r/{token}", response_class=HTMLResponse)
def recipient_page(token: str):
    c = db.conn(); r = c.execute("SELECT * FROM legacy WHERE token=?", (token,)).fetchone(); c.close()
    if not r or r["status"] != "delivered":
        return HTMLResponse("<body style='font-family:sans-serif;padding:2rem'><h2>This message is not available yet.</h2></body>", status_code=403)
    import html
    who, body = html.escape(r["recipient"]), html.escape(r["transcript"] or "")
    if r["audio_path"]:
        media = f"<p>Recorded in their own voice. Not a legal will.</p><audio controls src='/api/legacy/audio/{token}' style='width:100%'></audio><p style='color:#666'>{body}</p>"
    else:
        media = f"<p>Written in their own words. Not a legal will.</p><blockquote style='font-family:Georgia,serif;font-size:1.4rem;line-height:1.6;text-align:left;border-left:4px solid #1f5c5a;padding-left:1rem;white-space:pre-wrap'>{body}</blockquote>"
    return f"""<body style='font-family:sans-serif;max-width:560px;margin:3rem auto;padding:1rem;text-align:center;background:#f6efe3'>
<h2 style='font-family:Georgia,serif'>A message for {who}</h2>{media}</body>"""

@app.get("/api/legacy/draft-audio")
def legacy_draft_audio():
    p = legacyflow.FLOW.get("draft_path")
    if not p or not os.path.exists(p): raise HTTPException(404)
    return FileResponse(p, media_type="audio/webm")

@app.post("/api/legacy/flow/cancel")
def legacy_flow_cancel():
    legacyflow.reset(); return {"ok": True}

@app.get("/api/legacy/audio/{token}")
def legacy_audio(token: str):
    c = db.conn(); r = c.execute("SELECT audio_path,status FROM legacy WHERE token=?", (token,)).fetchone(); c.close()
    if not r or r["status"] != "delivered" or not r["audio_path"]: raise HTTPException(403)
    return FileResponse(r["audio_path"], media_type="audio/webm")

# ---------- absence ladder ----------
@app.post("/api/demo/simulate-absence")
def simulate_absence():
    c = db.conn()
    c.execute("UPDATE absence SET level=1, last_seen=?", ((datetime.datetime.now() - datetime.timedelta(days=30)).isoformat(),))
    c.execute("UPDATE trusted SET confirmed=0"); c.commit(); c.close()
    log_alert("checkin_1", "No contact for 30 days: gentle check-in sent to patient")
    return {"level": 1}

@app.post("/api/absence/escalate")
def escalate():
    c = db.conn(); lvl = c.execute("SELECT level FROM absence").fetchone()["level"]
    if lvl in (0, 3): c.close(); return {"level": lvl}
    nxt = min(lvl + 1, 3); c.execute("UPDATE absence SET level=?", (nxt,)); c.commit(); c.close()
    log_alert(f"checkin_{nxt}", "Escalated check-in" if nxt < 3 else "Awaiting two trusted contacts to confirm")
    return {"level": nxt}

@app.post("/api/trusted/confirm/{token}")
def trusted_confirm(token: str):
    c = db.conn()
    c.execute("UPDATE trusted SET confirmed=1 WHERE token=?", (token,))
    lvl = c.execute("SELECT level FROM absence").fetchone()["level"]
    done = c.execute("SELECT COUNT(*) n FROM trusted WHERE confirmed=1").fetchone()["n"]
    total = c.execute("SELECT COUNT(*) n FROM trusted").fetchone()["n"]
    released = []
    if lvl >= 3 and done >= 2 and done == total:
        for r in c.execute("SELECT id FROM legacy WHERE status='scheduled' AND trigger_type='absence'"): released.append(r["id"])
    c.commit(); c.close()
    for m in released: deliver(m)
    return {"confirmed": done, "needed": 2, "released": released}

@app.get("/api/absence")
def absence_state():
    c = db.conn()
    a = dict(c.execute("SELECT level,last_seen FROM absence").fetchone())
    a["trusted"] = [dict(r) for r in c.execute("SELECT name,token,confirmed FROM trusted")]
    c.close(); return a

# ---------- caregiver ----------
@app.get("/api/caregiver")
def caregiver():
    c = db.conn()
    em = [dict(r) for r in c.execute("SELECT day, ROUND(AVG(score),1) score, GROUP_CONCAT(DISTINCT label) labels FROM emotion_log GROUP BY day ORDER BY day")]
    topics = [r["topic"] for r in c.execute("SELECT topic FROM emotion_log WHERE topic!='' ORDER BY id DESC LIMIT 6")]
    al = [dict(r) for r in c.execute("SELECT ts,kind,detail FROM alerts ORDER BY id DESC LIMIT 10")]
    c.close()
    return {"emotions": em, "topics": topics, "alerts": al, "graph": memory.graph_backend()}

# ---------- import voice notes (builds the patient's story from recordings) ----------
@app.post("/api/import/start")
def import_start(name: str = Form(...), clear: str = Form("false"), confirm: str = Form("false")):
    if not C.GROQ_API_KEY:
        raise HTTPException(503, "key not set: add GROQ_API_KEY to .env to import voice notes")
    name = name.strip()[:60]
    if not name:
        raise HTTPException(400, "Please enter the patient's name")
    c = db.conn()
    if clear == "true":
        if confirm != "true":
            raise HTTPException(400, "Clearing existing data needs confirmation")
        for t in ("emotion_log", "alerts"):
            c.execute(f"DELETE FROM {t}")
        memory.clear_all()
    c.execute("DELETE FROM profile"); c.execute("INSERT INTO profile(name,lang) VALUES(?, 'ta')", (name,))
    c.commit(); c.close()
    return {"ok": True, "name": name, "cleared": clear == "true", "graph": memory.graph_backend()}

@app.post("/api/import/clip")
async def import_clip(audio: UploadFile = File(...), days_ago: int = Form(0)):
    if not C.GROQ_API_KEY:
        raise HTTPException(503, "key not set: add GROQ_API_KEY to .env to import voice notes")
    day = (datetime.date.today() - datetime.timedelta(days=max(0, min(days_ago, 365)))).isoformat()
    raw = await audio.read()
    if len(raw) > 15_000_000:
        raise HTTPException(413, "Clip too large (max 15 MB)")
    try:
        heard, lang, ok = speech.stt(raw, audio.filename or "clip.webm", audio.content_type or "")
    except Exception as e:
        raise HTTPException(502, f"Speech service error: {e}")
    if not heard:
        return {"ok": False, "day": day, "reason": "No speech detected in this clip"}
    tamil = speech.is_tamil(heard, lang)
    try:
        en = speech.translate(heard, "ta", "en") if tamil else heard
    except Exception:
        en = heard
    crisis_hit = safety.crisis(heard, en)
    if crisis_hit:
        c = db.conn(); c.execute("INSERT INTO alerts(ts,kind,detail) VALUES(?,?,?)", (day + "T12:00:00", "crisis", (en or heard)[:200])); c.commit(); c.close()
    j = extract.run(en, heard, "ta" if tamil else "en", day) or {}
    return {"ok": True, "day": day, "heard": heard, "english": en, "language": "ta" if tamil else "en", "confident": ok,
            "emotion": j.get("emotion"), "score": j.get("score"), "risk": bool(j.get("risk")) or crisis_hit,
            "topic": j.get("topic"), "facts": j.get("facts", []), "relations": j.get("relations", []),
            "medical_question": safety.medical_question(heard, en)}

@app.get("/api/profile")
def profile():
    c = db.conn(); r = c.execute("SELECT name,lang FROM profile LIMIT 1").fetchone(); c.close()
    return dict(r) if r else {"name": "", "lang": "en"}

@app.get("/api/health")
def health():
    return {"ok": True, "groq": bool(C.GROQ_API_KEY), "sarvam": bool(C.SARVAM_API_KEY), "graph": memory.graph_backend()}

# Only spoken replies are public static files. Legacy recordings are never served from a static folder.
os.makedirs(os.path.join(C.MEDIA, "replies"), exist_ok=True)
app.mount("/media/replies", StaticFiles(directory=os.path.join(C.MEDIA, "replies")), name="replies")
app.mount("/", StaticFiles(directory=FRONT, html=True), name="front")
