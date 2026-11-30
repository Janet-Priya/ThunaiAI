"""Wipe test data and restore the clean demo state (Lakshmi seed). Run with the server stopped."""
import os, shutil, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "backend"))
from app import config as C, db, seed
from app.services import memory
shutil.rmtree(os.path.join(C.DATA, "chroma"), ignore_errors=True)
for f in ("app.db",):
    p = os.path.join(C.DATA, f)
    if os.path.exists(p): os.remove(p)
for d in ("replies", "legacy"):
    shutil.rmtree(os.path.join(C.MEDIA, d), ignore_errors=True); os.makedirs(os.path.join(C.MEDIA, d))
if memory._neo():
    with memory._neo().session() as s: s.run("MATCH (n) DETACH DELETE n")
db.init(); seed.run()
print("reset ok; graph:", memory.graph_backend(), "| memories:", memory.col().count())
