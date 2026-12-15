"""Pure helpers for job matching: PII removal, query text, fit levels and LLM envelopes."""

import re
import unicodedata

from pydantic import ValidationError

from app.core.pii import scrub_pii
from app.modules.job_matching.schemas import (
    FitLevel,
    LlmJobQuery,
    LlmMatchExplanations,
    _clean_list,
)

NEEDS_MAX = 1000
MAX_CV_CHARS = 12_000
MAX_JOB_FIELD_CHARS = 3_000
EXPLANATION_ITEMS = 3
EXPLANATION_CHARS = 300

# Cosine similarity cut-offs; internal only and never returned to users. Calibrated on
# Cohere embed-v4.0, where unrelated Vietnamese texts still score about 0.35-0.4.
MIN_SIMILARITY = 0.45
HIGH_SIMILARITY = 0.65
MEDIUM_SIMILARITY = 0.55

_HEADER_LINES = 6
_PERSONAL_LABEL = re.compile(
    r"^\s*(họ\s*(và)?\s*tên|tên|full\s*name|name|ngày\s*sinh|date\s*of\s*birth|dob|"
    r"giới\s*tính|gender|địa\s*chỉ|address|quê\s*quán|tình\s*trạng\s*hôn\s*nhân|"
    r"marital\s*status|cccd|cmnd|căn\s*cước)\s*[:：]",
    re.IGNORECASE,
)


# Full calendar dates are almost always birth dates on a CV; month/year ranges stay.
_FULL_DATE = re.compile(r"(?<!\d)\d{1,2}[/.\-]\d{1,2}[/.\-](?:19|20)\d{2}(?!\d)")


def _looks_like_name(line: str) -> bool:
    words = line.split()
    return (
        2 <= len(words) <= 5
        and len(line) <= 60
        and not any(char.isdigit() or char in ":@/|" for char in line)
        and all(word[0].isupper() for word in words)
    )


def strip_cv_header(text: str) -> str:
    """Drop name-like header lines and personal-detail lines; the name is unknown here."""
    text = unicodedata.normalize("NFC", text)
    kept, header_seen = [], 0
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            kept.append("")
            continue
        header_seen += 1
        if _PERSONAL_LABEL.match(stripped):
            continue
        if header_seen <= _HEADER_LINES and _looks_like_name(stripped):
            continue
        kept.append(stripped)
    text = _FULL_DATE.sub("[ngày]", "\n".join(kept))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def build_query_context(needs: str, cv_text: str | None, pii: list[str] | None = None) -> dict:
    """The only candidate data the Rewrite agent sees: scrubbed needs and CV text.

    ``pii`` holds the contact details the candidate typed (name, email, phone) so they
    are removed wherever they appear, not only in the CV header.
    """
    known = [value for value in (pii or []) if value]
    cv = None
    if cv_text:
        cv = scrub_pii(strip_cv_header(cv_text), known)[:MAX_CV_CHARS]
    return {"needs": scrub_pii(needs, known)[:NEEDS_MAX], "cv": cv}


def parse_query(raw: object) -> LlmJobQuery:
    try:
        return LlmJobQuery.model_validate(raw)
    except ValidationError as exc:
        raise ValueError("Invalid job query") from exc


def query_text(query: LlmJobQuery) -> str:
    """Embedding input laid out like ``job_text`` so both sides share one vocabulary."""
    lines = []
    if query.roles:
        lines.append("Vị trí: " + ", ".join(query.roles))
    if query.skills:
        lines.append("Kỹ năng: " + ", ".join(query.skills))
    if query.experience_years is not None or query.seniority:
        parts = []
        if query.experience_years is not None:
            parts.append(f"{query.experience_years.normalize():f} năm")
        if query.seniority:
            parts.append(query.seniority)
        lines.append("Kinh nghiệm: " + ", ".join(parts))
    if query.preferred_locations:
        lines.append("Địa điểm: " + ", ".join(query.preferred_locations))
    if query.preferred_work_modes:
        lines.append("Hình thức: " + ", ".join(query.preferred_work_modes))
    lines.append(query.search_text)
    return "\n".join(lines)


def job_text(job, department_name: str, criteria_names: list[str]) -> str:
    """Embedding input for a posting: public content plus criterion names, no weights."""
    lines = [f"Vị trí: {job.title}", f"Phòng ban: {department_name}"]
    if job.work_mode:
        lines.append(f"Hình thức: {job.work_mode}")
    if job.location:
        lines.append(f"Địa điểm: {job.location}")
    if criteria_names:
        lines.append("Tiêu chí: " + ", ".join(criteria_names))
    if job.requirements:
        lines.append("Yêu cầu: " + job.requirements[:MAX_JOB_FIELD_CHARS])
    if job.description:
        lines.append("Mô tả: " + job.description[:MAX_JOB_FIELD_CHARS])
    return "\n".join(lines)


def fit_level(similarity: float) -> FitLevel:
    if similarity >= HIGH_SIMILARITY:
        return "HIGH"
    if similarity >= MEDIUM_SIMILARITY:
        return "MEDIUM"
    return "LOW"


def explanation_context(query: LlmJobQuery, jobs: list[tuple]) -> dict:
    """``jobs`` holds (job, department_name, [(criterion_name, mandatory)]) in rank order."""
    return {
        "candidate": query.model_dump(mode="json", exclude={"search_text"}),
        "jobs": [
            {
                "ref": f"J{index}",
                "title": job.title,
                "department": department,
                "work_mode": job.work_mode,
                "location": job.location,
                "requirements": (job.requirements or "")[:MAX_JOB_FIELD_CHARS],
                "description": (job.description or "")[:MAX_JOB_FIELD_CHARS],
                "criteria": [
                    {"name": name, "mandatory": mandatory} for name, mandatory in criteria
                ],
            }
            for index, (job, department, criteria) in enumerate(jobs, start=1)
        ],
    }


def _short(values: list[str]) -> list[str]:
    cleaned = [" ".join(str(value).split())[:EXPLANATION_CHARS] for value in values]
    return _clean_list(cleaned, EXPLANATION_ITEMS)


def normalize_explanations(raw: object, refs: list[str]) -> dict[str, tuple[list, list]]:
    """Map ref -> (reasons, missing); invalid output yields no explanations at all."""
    try:
        parsed = LlmMatchExplanations.model_validate(raw)
    except ValidationError:
        return {}
    allowed, result = set(refs), {}
    for item in parsed.matches:
        if item.ref in allowed and item.ref not in result:
            result[item.ref] = (_short(item.reasons), _short(item.missing))
    return result
