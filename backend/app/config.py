import os
from dotenv import load_dotenv
load_dotenv()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
SARVAM_API_KEY = os.getenv("SARVAM_API_KEY", "")
NEO4J_URI = os.getenv("NEO4J_URI", "")
NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "")
EMBED_MODEL = os.getenv("EMBED_MODEL", "sentence-transformers/paraphrase-multilingual-mpnet-base-v2")
LLM_MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-120b")
PATIENT_ID = "lakshmi"
BASE = os.path.abspath(os.getenv("APP_ROOT") or os.path.join(os.path.dirname(__file__), "..", ".."))
MEDIA = os.path.join(BASE, "media")
DATA = os.path.join(BASE, "data")
