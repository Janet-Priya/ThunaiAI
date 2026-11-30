"""Hybrid memory: ChromaDB (vector) + Neo4j (graph, in-memory fallback)."""
import os, uuid, datetime
from .. import config as C

_chroma = None
_embed = None

def _embedder():
    global _embed
    if _embed is None:
        from sentence_transformers import SentenceTransformer
        _embed = SentenceTransformer(C.EMBED_MODEL)
    return _embed

def embed(texts):
    return _embedder().encode(list(texts), normalize_embeddings=True).tolist()

def col():
    global _chroma
    if _chroma is None:
        import chromadb
        client = chromadb.PersistentClient(path=os.path.join(C.DATA, "chroma"))
        _chroma = client.get_or_create_collection("memories", embedding_function=None,
                                                  metadata={"hnsw:space": "cosine"})
    return _chroma

def add_memory(text_en: str, text_orig: str = "", lang: str = "en", date: str | None = None):
    col().add(ids=[str(uuid.uuid4())], documents=[text_en], embeddings=embed([text_en]),
              metadatas=[{"patient_id": C.PATIENT_ID, "date": date or datetime.date.today().isoformat(),
                          "lang": lang, "orig": text_orig}])

def recall(query_en: str, k=4, max_dist=0.65):
    if col().count() == 0:
        return []
    r = col().query(query_embeddings=embed([query_en]), n_results=k, where={"patient_id": C.PATIENT_ID})
    out = []
    for d, m, dist in zip(r["documents"][0], r["metadatas"][0], r["distances"][0]):
        if dist <= max_dist:
            out.append({"text": d, "date": m.get("date", ""), "dist": round(dist, 3)})
    return out

# ---- graph ----
_mem_graph = []   # fallback: (a, rel, b, props)
_driver = None
def _neo():
    global _driver
    if _driver is None and C.NEO4J_URI:
        from neo4j import GraphDatabase
        _driver = GraphDatabase.driver(C.NEO4J_URI, auth=(C.NEO4J_USER, C.NEO4J_PASSWORD))
    return _driver

def graph_backend(): return "neo4j" if _neo() else "in-memory"

FIRST_PERSON = {"i", "me", "myself", "patient", "she", "her", "the patient"}
ROLES = ("husband", "wife", "daughter", "son", "mother", "father", "brother", "sister", "grandson", "granddaughter",
         "son-in-law", "daughter-in-law", "friend", "neighbour", "doctor", "nurse")

def patient_name() -> str:
    from .. import db
    c = db.conn(); r = c.execute("SELECT name FROM profile LIMIT 1").fetchone(); c.close()
    return (r["name"] if r and r["name"] else "Patient")

def _edges_from_patient():
    """(relation, target) pairs for the patient, from whichever graph backend is active."""
    me = patient_name(); d = _neo()
    if d:
        with d.session() as s:
            return [(r["r"], r["b"]) for r in s.run("MATCH (x:Entity {name:$p})-[r]->(y) RETURN type(r) AS r, y.name AS b", p=me)]
    return [(r, b) for a, r, b, _ in _mem_graph if a == me]

def canon(name: str) -> str:
    """Resolve 'I' to the patient and 'my husband' to the person already known in that role. No hardcoded names."""
    n = " ".join(str(name).split()).strip(".,")
    low = n.lower().removeprefix("my ").removeprefix("her ").removeprefix("late ").strip()
    if n.lower() in FIRST_PERSON:
        return patient_name()
    if low in ROLES:
        hits = {b for r, b in _edges_from_patient() if low.upper().replace("-", "_") in r.upper()}
        if len(hits) == 1:
            return hits.pop()
    return n

def clear_all():
    global _chroma
    import chromadb
    client = chromadb.PersistentClient(path=os.path.join(C.DATA, "chroma"))
    try: client.delete_collection("memories")
    except Exception: pass
    _chroma = None
    _mem_graph.clear()
    d = _neo()
    if d:
        with d.session() as s: s.run("MATCH (n:Entity) DETACH DELETE n")

def add_relation(a: str, rel: str, b: str, props: dict | None = None):
    a, b = canon(a), canon(b)
    if a == b:
        return
    rel = "".join(ch for ch in rel.upper().replace(" ", "_") if ch.isalnum() or ch == "_") or "RELATED_TO"
    props = props or {}
    d = _neo()
    if d:
        with d.session() as s:
            s.run(f"MERGE (x:Entity {{name:$a}}) MERGE (y:Entity {{name:$b}}) "
                  f"MERGE (x)-[r:{rel}]->(y) SET r += $p", a=a, b=b, p=props)
    else:
        if not any(x[:3] == (a, rel, b) for x in _mem_graph):
            _mem_graph.append((a, rel, b, props))

def graph_facts(limit=12):
    d = _neo()
    if d:
        with d.session() as s:
            rows = s.run("MATCH (x:Entity {name:$p})-[r]->(y) RETURN x.name AS a, type(r) AS r, y.name AS b, properties(r) AS p "
                         "UNION MATCH (x:Entity)-[r]->(y) WHERE x.name <> $p RETURN x.name AS a, type(r) AS r, y.name AS b, properties(r) AS p LIMIT $n",
                         p=patient_name(), n=limit)
            return [f"{r['a']} -{r['r']}-> {r['b']} {r['p'] or ''}".strip() for r in rows]
    return [f"{a} -{r}-> {b} {p or ''}".strip() for a, r, b, p in _mem_graph[:limit]]
