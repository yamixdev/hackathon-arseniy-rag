"""Environment-backed process settings and build version."""

from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]
# uv runs the project from source without installing a wheel.
try:
    VERSION = version("hackathon-arseniy-rag")
except PackageNotFoundError:
    from tomllib import loads

    VERSION = loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


class Settings(BaseSettings):
    """Resolve environment overrides once at bootstrap."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    db_path: Path = Path("data/knowledge-v2.db")
    web_dist: Path = ROOT / "web"
    llm_mode: Literal["mock", "real"] = "mock"
    llm_base_url: str = ""
    llm_api_key: SecretStr = SecretStr("")
    llm_model: str = ""
    llm_timeout_seconds: float = Field(30, gt=0, le=120)
    llm_max_retries: int = Field(1, ge=0, le=1)
    top_k: int = Field(8, ge=1, le=8)
    abstain_threshold: float = Field(0.5, gt=0, le=1)

    @property
    def llm_configured(self) -> bool:
        """Check the complete provider configuration without network access."""
        return self.llm_mode == "real" and all(
            (
                self.llm_base_url.strip(),
                self.llm_model.strip(),
                self.llm_api_key.get_secret_value().strip(),
            )
        )
