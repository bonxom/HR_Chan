"""Structured screening boundary, independent of the query-rewriting LLM client."""

from typing import Protocol

from app.modules.applications.screening_contracts import (
    CriterionAssessment,
    ParsedCv,
    ReasonCode,
    ScoringContext,
)

PARSER_PROMPT_VERSION = "cv-parser-v1"
SCORER_PROMPT_VERSION = "cv-scorer-v1"
JOB_DRAFT_PROMPT_VERSION = "job-draft-v1"
INTERVIEW_PREP_PROMPT_VERSION = "interview-prep-v1"
CANDIDATE_COMPARE_PROMPT_VERSION = "candidate-compare-v1"
RESCHEDULE_PROMPT_VERSION = "reschedule-parse-v2"
JOB_QUERY_PROMPT_VERSION = "job-query-rewrite-v1"
JOB_MATCH_PROMPT_VERSION = "job-match-explain-v1"
TALENT_QUERY_PROMPT_VERSION = "talent-query-rewrite-v1"
TALENT_MATCH_PROMPT_VERSION = "talent-match-explain-v1"
PROBATION_PLAN_PROMPT_VERSION = "probation-plan-v1"


class ScreeningProviderError(Exception):
    """Allowlisted failure safe to persist or log; retries belong to the worker."""

    def __init__(self, reason: ReasonCode, retryable: bool = False) -> None:
        self.reason = reason
        self.retryable = retryable
        super().__init__(reason.value)


class ScreeningLLM(Protocol):
    async def parse_cv(self, text: str) -> ParsedCv: ...

    async def score_cv(
        self, text: str, profile: ParsedCv, context: ScoringContext
    ) -> list[CriterionAssessment]: ...

    async def draft_job(self, brief: dict, *, timeout: float | None = None) -> dict: ...

    async def interview_questions(self, context: dict, *, timeout: float | None = None) -> dict: ...

    async def probation_plan(self, context: dict, *, timeout: float | None = None) -> dict: ...

    async def compare_candidates(self, context: dict, *, timeout: float | None = None) -> dict: ...

    async def extract_reschedule(self, context: dict, *, timeout: float | None = None) -> dict: ...

    async def rewrite_job_query(self, context: dict, *, timeout: float | None = None) -> dict: ...

    async def explain_job_matches(self, context: dict, *, timeout: float | None = None) -> dict: ...

    async def rewrite_talent_query(
        self, context: dict, *, timeout: float | None = None
    ) -> dict: ...

    async def explain_talent_matches(
        self, context: dict, *, timeout: float | None = None
    ) -> dict: ...

    async def aclose(self) -> None: ...
