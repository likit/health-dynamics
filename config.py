import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
_knowledge_dir_setting = os.getenv("HEALTH_DYNAMICS_KNOWLEDGE_DIR", "").strip()
DEFAULT_KNOWLEDGE_DIR = Path(_knowledge_dir_setting or BASE_DIR / "knowledge").expanduser()
if not DEFAULT_KNOWLEDGE_DIR.is_absolute():
    DEFAULT_KNOWLEDGE_DIR = BASE_DIR / DEFAULT_KNOWLEDGE_DIR
DEFAULT_KNOWLEDGE_DIR = DEFAULT_KNOWLEDGE_DIR.resolve()


class Config:
    SESSION_COOKIE_SAMESITE = "Lax"
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-key")
    KNOWLEDGE_DIR = DEFAULT_KNOWLEDGE_DIR
    REAL_DATABASE_PATH = os.getenv("REAL_DATABASE_PATH", str(BASE_DIR / "health_dynamics.db"))
    SYNTHETIC_DATABASE_PATH = os.getenv(
        "SYNTHETIC_DATABASE_PATH",
        str(BASE_DIR / "health_dynamics_synthetic.db"),
    )
    REAL_DATASET_NAME = os.getenv("REAL_DATASET_NAME", "Mahidol Health Data")
    SYNTHETIC_DATASET_NAME = os.getenv("SYNTHETIC_DATASET_NAME", "Synthetic Health Data")
    SQLALCHEMY_DATABASE_URI = f"sqlite:///{REAL_DATABASE_PATH}"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    MIN_CELL_SIZE = int(os.getenv("MIN_CELL_SIZE", "5"))
    SCB_TYPHOON_API_KEY = os.getenv("SCB_TYPHOON_API_KEY", "")
    TYPHOON_BASE_URL = os.getenv("TYPHOON_BASE_URL", "https://api.opentyphoon.ai/v1")
    TYPHOON_MODEL = os.getenv("TYPHOON_MODEL", "typhoon-v2.5-30b-a3b-instruct")
    LOCAL_LLM_BASE_URL = os.getenv("LOCAL_LLM_BASE_URL", "http://localhost:11434/v1")
    LOCAL_LLM_MODEL = os.getenv(
        "LOCAL_LLM_MODEL",
        "ministral-3:3b",
    )
    LOCAL_LLM_API_KEY = os.getenv("LOCAL_LLM_API_KEY", "")
