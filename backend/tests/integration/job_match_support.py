"""Deterministic fakes for job matching; never imported by production code."""

from dataclasses import dataclass, field

from app.integrations.embeddings.openai_compatible import EMBEDDING_DIMENSIONS

# Each keyword owns one axis, so cosine similarity follows keyword overlap.
AXES = ("python", "backend", "postgresql", "kế toán", "thuế", "excel", "marketing", "seo")


class FakeEmbedder:
    def __init__(self, error: Exception | None = None):
        self.error = error
        self.calls: list[tuple[str, str]] = []

    async def embed(self, text: str, *, operation) -> list[float]:
        self.calls.append((text, str(operation)))
        if self.error is not None:
            raise self.error
        lowered = text.lower()
        vector = [0.0] * EMBEDDING_DIMENSIONS
        for index, keyword in enumerate(AXES):
            if keyword in lowered:
                vector[index] = 1.0
        # A small shared component keeps every vector non-zero (cosine is defined).
        vector[-1] = 0.05
        return vector

    async def aclose(self) -> None:
        pass


@dataclass
class FakeJobMatchLlm:
    query: dict | None = None
    rewrite_error: Exception | None = None
    explain_error: Exception | None = None
    explain_raw: dict | None = None
    contexts: list[dict] = field(default_factory=list)
    explained: list[dict] = field(default_factory=list)

    async def rewrite_job_query(self, context, *, timeout=None):
        self.contexts.append(context)
        if self.rewrite_error is not None:
            raise self.rewrite_error
        return self.query or {
            "skills": ["Python", "PostgreSQL"],
            "roles": ["Backend Developer"],
            "experience_years": 3,
            "search_text": "Lập trình viên backend Python, PostgreSQL",
        }

    async def explain_job_matches(self, context, *, timeout=None):
        self.explained.append(context)
        if self.explain_error is not None:
            raise self.explain_error
        if self.explain_raw is not None:
            return self.explain_raw
        return {
            "matches": [
                {
                    "ref": job["ref"],
                    "reasons": [f"Bạn có kỹ năng phù hợp với {job['title']}"],
                    "missing": ["Chứng chỉ AWS"],
                }
                for job in context["jobs"]
            ]
        }

    async def aclose(self) -> None:
        pass
