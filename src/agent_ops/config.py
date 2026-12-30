"""Settings, read from environment variables (prefix AGENT_OPS_) and from .env."""

from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AGENT_OPS_", env_file=".env", extra="ignore")

    # Secret because the URL contains the password: printing Settings must not show it.
    database_url: SecretStr
    storage_dir: Path = Path("data")

    llm_url: str = "http://127.0.0.1:58080"
    llm_model: str = "Qwen3-14B-Q4_K_M"
    llm_api_key: SecretStr | None = None
    llm_timeout_s: float = Field(default=180.0, gt=0)

    # Only for `evaluate judge`. It gets the same key.
    judge_url: str | None = None
    judge_model: str | None = None

    embedding_model: str = "BAAI/bge-m3"
    embedding_revision: str = "5617a9f61b028005a4858fdac845db406aefb181"
    reranker_model: str = "BAAI/bge-reranker-v2-m3"
    reranker_revision: str = "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
    device: str = "auto"
    # Servers for the two models above, for example llama.cpp. Without them they run in this
    # process. They get the same key as the language model.
    embedder_url: str | None = None
    reranker_url: str | None = None

    # Candidates of the vector search, passages re-ranked, passages shown to the language model.
    candidates: int = Field(default=50, ge=1, le=200)
    rerank_depth: int = Field(default=40, ge=1, le=200)
    context_passages: int = Field(default=6, ge=1, le=20)

    @property
    def documents_dir(self) -> Path:
        return self.storage_dir / "documents"


def load_settings() -> Settings:
    return Settings()
