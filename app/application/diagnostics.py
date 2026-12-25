"""Readiness policy independent of provider transports and server configuration."""

from collections.abc import Callable
from dataclasses import dataclass

from app.application.ports import Retriever


@dataclass(frozen=True)
class ModelStatus:
    """Current provider readiness without a client instance or credentials."""

    configured: bool
    real_mode: bool
    model: str
    reachable: bool | None


class Diagnostics:
    """Distinguish process availability, effective corpus contents and generation mode."""

    def __init__(self, index: Retriever, model: Callable[[], ModelStatus], version: str) -> None:
        """Bind corpus readiness and provider status without transport dependencies."""
        self.index = index
        self.model = model
        self.version = version

    def health(self, corpus_id: str) -> dict:
        """Read current readiness without assuming that a stored chunk is effective."""
        stats, model = self.index.stats(corpus_id), self.model()
        mode = (
            "model"
            if model.configured
            else ("configuration_error" if model.real_mode else "extract")
        )
        return {
            "status": "ok"
            if stats["chunks"] and model.configured and model.reachable is not False
            else "degraded",
            "version": self.version,
            "process": "alive",
            "index_ready": bool(stats["chunks"]),
            "generation_mode": mode,
            "index": stats,
            "llm": {
                "configured": model.configured,
                "model": model.model,
                "reachable": model.reachable,
            },
        }
