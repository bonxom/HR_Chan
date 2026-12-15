from typing import Protocol

from app.modules.ai_usage.contracts import Operation


class EmbeddingClient(Protocol):
    """Turns text into a fixed-size vector; every call is metered under ``operation``."""

    async def embed(self, text: str, *, operation: Operation) -> list[float]: ...

    async def aclose(self) -> None: ...
