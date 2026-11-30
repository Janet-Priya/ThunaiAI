import datetime
from . import llm, memory
from .. import db, config as C

PROMPT = """You read ONE message from a cancer patient talking to a companion and return JSON only:
{"emotion":"calm|happy|sad|anxious|lonely|afraid|angry|hopeful",
 "score":1-10 (10 = very positive),
 "risk":0 or 1 (1 only if hopeless, self-harm, or severe distress),
 "topic":"2-4 words",
 "facts":["short, durable, literal facts she stated, third person, e.g. 'Her daughter Divya is getting married in April'"],
 "relations":[["I","RELATION","Name"]]}

STRICT RULES
- List EVERY distinct fact, worry, fear or wish she stated (one item each); do not merge or skip worries. Record only what she explicitly said. NEVER infer. Do not say someone died, left, is ill, or is absent unless she said so.
  Missing someone, remembering someone, or feeling alone does NOT mean they died.
- relations: subject is always "I". RELATION must be exactly one of:
  DAUGHTER, SON, HUSBAND, WIFE, MOTHER, FATHER, SIBLING, GRANDCHILD, FRIEND, DOCTOR  (object = that person's NAME, only if she gave a name),
  UNDERGOING (a treatment she named), FEARS (a fear she stated), UPCOMING_EVENT (an event she named), LIKES (a food/activity).
- Never output feelings as relations. If a family member has no name in the message, omit the relation (keep it only in facts).
- Empty lists are fine."""

ALLOWED = {"DAUGHTER", "SON", "HUSBAND", "WIFE", "MOTHER", "FATHER", "SIBLING", "GRANDCHILD", "FRIEND", "DOCTOR",
           "UNDERGOING", "FEARS", "UPCOMING_EVENT", "LIKES"}
FAMILY = ALLOWED - {"UNDERGOING", "FEARS", "UPCOMING_EVENT", "LIKES"}

def clean_relations(rels):
    out = []
    for r in rels or []:
        if not (isinstance(r, list) and len(r) == 3):
            continue
        rel = str(r[1]).upper().replace(" ", "_")
        obj = str(r[2]).strip()
        if rel not in ALLOWED or not obj:
            continue
        if rel in FAMILY and (obj.lower() in memory.ROLES or obj.lower().startswith(("my ", "her ", "his "))):
            continue   # unnamed family member: don't invent a node
        out.append(["I", rel, obj])
    return out

def run(text_en: str, text_orig: str, lang: str, day: str | None = None):
    j = llm.chat_json([{"role": "system", "content": PROMPT}, {"role": "user", "content": text_en}])
    if not j:
        return {}
    today = day or datetime.date.today().isoformat()
    ts = (day + "T12:00:00") if day else datetime.datetime.now().isoformat(timespec="seconds")
    c = db.conn()
    c.execute("INSERT INTO emotion_log(day,label,score,risk,topic) VALUES(?,?,?,?,?)",
              (today, j.get("emotion", "calm"), int(j.get("score", 5)), int(j.get("risk", 0)), j.get("topic", "")))
    if int(j.get("risk", 0)):
        c.execute("INSERT INTO alerts(ts,kind,detail) VALUES(?,?,?)", (ts, "distress", text_en[:200]))
    c.commit(); c.close()
    for f in j.get("facts", [])[:4]:
        memory.add_memory(f, text_orig, lang, today)
    j["relations"] = clean_relations(j.get("relations"))
    for rel in j["relations"][:5]:
        memory.add_relation(rel[0], rel[1], rel[2])
    return j
