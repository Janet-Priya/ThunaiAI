import datetime, random
from . import db
from .services import memory

def run():
    c = db.conn()
    if c.execute("SELECT COUNT(*) FROM profile").fetchone()[0] == 0:
        c.execute("INSERT INTO profile(name,lang) VALUES('Lakshmi','ta')"); c.commit()
    if c.execute("SELECT COUNT(*) FROM emotion_log").fetchone()[0] == 0:
        random.seed(7)
        today = datetime.date.today()
        labels = {range(1, 4): "sad", range(4, 6): "anxious", range(6, 8): "calm", range(8, 11): "hopeful"}
        for i in range(14, 0, -1):
            score = max(2, min(9, int(4 + (14 - i) * 0.3 + random.randint(-2, 2))))
            lab = next(v for k, v in labels.items() if score in k)
            c.execute("INSERT INTO emotion_log(day,label,score,risk,topic) VALUES(?,?,?,?,?)",
                      ((today - datetime.timedelta(days=i)).isoformat(), lab, score, 0, random.choice(["Priya wedding", "treatment fear", "late husband", "food", "family", "sleep"])))
        c.execute("INSERT INTO trusted(name,contact,token) VALUES('Priya (daughter)','priya@example.com','tok-priya'),('Dr. Meena (care team)','care@example.com','tok-care')")
        c.execute("INSERT INTO absence(level,last_seen) VALUES(0,?)", (datetime.datetime.now().isoformat(),))
        c.commit()
    if memory.col().count() == 0:
        notes = [
            ("Lakshmi's daughter Priya is getting married in March and Lakshmi wants to see the wedding.", -7),
            ("Lakshmi worries she is a burden to her family during treatment.", -6),
            ("Lakshmi's late husband Raman loved to sing; she misses him most in the evenings.", -5),
            ("Lakshmi loves making sambar and payasam, and cannot cook as much now.", -4),
            ("Lakshmi felt very tired after her last chemotherapy session and slept most of the day.", -3),
            ("Lakshmi is afraid of losing her hair before the wedding.", -8),
            ("Lakshmi enjoys listening to old Tamil film songs in the morning.", -2),
            ("Lakshmi's son Karthik lives abroad and calls every Sunday.", -9),
        ]
        for t, d in notes:
            memory.add_memory(t, "", "en", (datetime.date.today() + datetime.timedelta(days=d)).isoformat())
    if not memory._neo() and not memory._mem_graph or memory._neo():
        for a, r, b, p in [("Lakshmi", "DAUGHTER", "Priya", {}), ("Priya", "GETTING_MARRIED", "Wedding", {"month": "March"}),
                           ("Lakshmi", "LATE_HUSBAND", "Raman", {}), ("Lakshmi", "SON", "Karthik", {}),
                           ("Lakshmi", "FEARS", "Being a burden", {}), ("Lakshmi", "FEARS", "Losing hair before wedding", {}),
                           ("Lakshmi", "UNDERGOING", "Chemotherapy", {}), ("Lakshmi", "LOVES", "Sambar", {})]:
            memory.add_relation(a, r, b, p)
    c.close()
