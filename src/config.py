"""Application configuration loaded from environment."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def load_env_file(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def _path_from_env(name: str, default: str) -> Path:
    raw = os.environ.get(name, default)
    path = Path(raw)
    return path if path.is_absolute() else PROJECT_ROOT / path


def _think_env() -> bool | None:
    """OLLAMA_THINK: 0 = päättely pois (oletus), 1 = päälle, auto = jätetään mallin oletukseen."""
    raw = os.environ.get("OLLAMA_THINK", "0").strip().lower()
    if raw == "auto":
        return None
    return raw not in {"0", "false", "no", "off", ""}


def _bool_env(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off", ""}


@dataclass(frozen=True)
class Settings:
    app_host: str
    app_port: int
    vector_store_dir: Path
    ollama_base_url: str
    ollama_model: str
    embedding_model: str
    similarity_threshold: float
    top_k_chunks: int
    max_message_chars: int
    ollama_timeout_seconds: float
    ollama_keep_alive: str
    ollama_think: bool | None
    ollama_num_gpu: int | None
    static_dir: Path
    sources_registry_path: Path
    law_registry_path: Path
    query_expansion: bool
    search_candidates: int
    context_chunks: int
    law_min_chunks: int
    law_score_margin: float
    answer_max_tokens: int
    llm_provider: str
    cf_account_id: str
    cf_ai_token: str
    workers_ai_model: str
    workers_ai_daily_limit: int
    workers_ai_timeout_seconds: float
    metrics_enabled: bool
    metrics_dir: Path
    feedback_enabled: bool
    feedback_dir: Path
    feedback_retention_days: int
    feedback_daily_cap: int

    @classmethod
    def load(cls) -> Settings:
        load_env_file(PROJECT_ROOT / ".env")
        load_env_file(PROJECT_ROOT / ".env.example")
        return cls(
            app_host=os.environ.get("APP_HOST", "127.0.0.1"),
            app_port=int(os.environ.get("APP_PORT", "8000")),
            vector_store_dir=_path_from_env("VECTOR_STORE_DIR", "data/vector_store"),
            ollama_base_url=os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/"),
            ollama_model=os.environ.get("OLLAMA_MODEL", "ahma-gemma3-4b"),
            embedding_model=os.environ.get("OLLAMA_EMBEDDING_MODEL", "embeddinggemma"),
            similarity_threshold=float(os.environ.get("SIMILARITY_THRESHOLD", "0.52")),
            top_k_chunks=int(os.environ.get("TOP_K_CHUNKS", "3")),
            max_message_chars=int(os.environ.get("MAX_MESSAGE_CHARS", "2000")),
            ollama_timeout_seconds=float(os.environ.get("OLLAMA_TIMEOUT_SECONDS", "120")),
            ollama_keep_alive=os.environ.get("OLLAMA_KEEP_ALIVE", "24h"),
            ollama_think=_think_env(),
            ollama_num_gpu=int(os.environ["OLLAMA_NUM_GPU"]) if os.environ.get("OLLAMA_NUM_GPU", "").strip() else None,
            static_dir=PROJECT_ROOT / "src" / "static",
            sources_registry_path=_path_from_env("SOURCES_REGISTRY_PATH", "data/sources_registry.json"),
            law_registry_path=_path_from_env("LAW_REGISTRY_PATH", "data/law_registry.json"),
            query_expansion=_bool_env("QUERY_EXPANSION", True),
            search_candidates=int(os.environ.get("SEARCH_CANDIDATES", "12")),
            context_chunks=int(os.environ.get("CONTEXT_CHUNKS", "6")),
            law_min_chunks=int(os.environ.get("LAW_MIN_CHUNKS", "3")),
            law_score_margin=float(os.environ.get("LAW_SCORE_MARGIN", "0.08")),
            answer_max_tokens=int(os.environ.get("ANSWER_MAX_TOKENS", "512")),
            llm_provider=os.environ.get("LLM_PROVIDER", "ollama").strip().lower(),
            cf_account_id=os.environ.get("CF_ACCOUNT_ID", "").strip(),
            cf_ai_token=os.environ.get("CF_AI_TOKEN", "").strip(),
            workers_ai_model=os.environ.get("WORKERS_AI_MODEL", "@cf/google/gemma-4-26b-a4b-it").strip(),
            workers_ai_daily_limit=int(os.environ.get("WORKERS_AI_DAILY_LIMIT", "150")),
            workers_ai_timeout_seconds=float(os.environ.get("WORKERS_AI_TIMEOUT_SECONDS", "60")),
            metrics_enabled=_bool_env("METRICS_ENABLED", True),
            metrics_dir=_path_from_env("METRICS_DIR", "data/metrics"),
            feedback_enabled=_bool_env("FEEDBACK_ENABLED", True),
            feedback_dir=_path_from_env("FEEDBACK_DIR", "data/feedback"),
            feedback_retention_days=int(os.environ.get("FEEDBACK_RETENTION_DAYS", "30")),
            feedback_daily_cap=int(os.environ.get("FEEDBACK_DAILY_CAP", "200")),
        )


settings = Settings.load()
