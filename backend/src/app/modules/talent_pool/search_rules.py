"""Pure helpers for talent-pool search: PII-free CV text, query text, LLM envelopes.

CV text comes only from the parsed profile (skills, roles, experience, education,
certificates), never from the raw file, and the candidate's own name, email and phone
are scrubbed again in case the parser copied them into a description.
"""

from pydantic import ValidationError

from app.core.pii import scrub_pii, scrub_tree
from app.modules.applications.screening_repository import cached_profile
from app.modules.talent_pool.schemas import (
    LlmTalentExplanations,
    LlmTalentQuery,
    _clean_list,
)

CV_TEXT_MAX = 4000
DESCRIPTION_CHARS = 400
SUMMARY_ITEMS = 8
MATCHED_SKILLS = 5
EXPLANATION_ITEMS = 3
EXPLANATION_CHARS = 300


def _join(*parts: str | None, sep: str = ", ") -> str:
    return sep.join(part.strip() for part in parts if part and part.strip())


def cv_text(parsed_data: object, pii: list[str]) -> str | None:
    """Embedding input for a consented CV, laid out like the query text; None if empty."""
    stored = cached_profile(parsed_data)
    if stored is None:
        return None
    profile = stored.profile
    lines = []
    roles = _clean_list([item.role.strip() for item in profile.experience if item.role], 10)
    if roles:
        lines.append("Vị trí: " + ", ".join(roles))
    if profile.skills:
        lines.append("Kỹ năng: " + ", ".join(profile.skills))
    for item in profile.experience:
        head = _join(item.role, item.company and f"tại {item.company}", item.period, sep=" ")
        body = (item.description or "")[:DESCRIPTION_CHARS]
        line = _join(head, body, sep=": ")
        if line:
            lines.append("Kinh nghiệm: " + line)
    for item in profile.education:
        line = _join(item.degree, item.field_of_study, item.institution)
        if line:
            lines.append("Học vấn: " + line)
    certificates = [_join(item.name, item.issuer) for item in profile.certificates if item.name]
    if certificates:
        lines.append("Chứng chỉ: " + "; ".join(certificates))
    if not lines:
        return None
    return scrub_pii("\n".join(lines), pii)[:CV_TEXT_MAX]


def profile_summary(parsed_data: object, pii: list[str]) -> dict:
    """What the explanation agent sees about one candidate: no name or contact details."""
    stored = cached_profile(parsed_data)
    if stored is None:
        return {"skills": [], "experience": [], "education": [], "certificates": []}
    profile = stored.profile
    summary = {
        "skills": list(profile.skills[:40]),
        "experience": [
            {
                "role": item.role,
                "period": item.period,
                "description": (item.description or "")[:DESCRIPTION_CHARS] or None,
            }
            for item in profile.experience[:SUMMARY_ITEMS]
        ],
        "education": [
            _join(item.degree, item.field_of_study, item.institution)
            for item in profile.education[:SUMMARY_ITEMS]
        ],
        "certificates": [item.name for item in profile.certificates[:SUMMARY_ITEMS] if item.name],
    }
    return scrub_tree(summary, pii)


def parse_talent_query(raw: object) -> LlmTalentQuery:
    try:
        return LlmTalentQuery.model_validate(raw)
    except ValidationError as exc:
        raise ValueError("Invalid talent query") from exc


def talent_query_text(query: LlmTalentQuery) -> str:
    """Embedding input for the search, sharing ``cv_text``'s vocabulary."""
    lines = []
    if query.roles:
        lines.append("Vị trí: " + ", ".join(query.roles))
    if query.skills:
        lines.append("Kỹ năng: " + ", ".join(query.skills))
    if query.experience_years is not None:
        lines.append(f"Kinh nghiệm: {query.experience_years.normalize():f} năm")
    lines.append(query.search_text)
    return "\n".join(lines)


def _short(values: list[str], limit: int) -> list[str]:
    cleaned = [" ".join(str(value).split())[:EXPLANATION_CHARS] for value in values]
    return _clean_list(cleaned, limit)


def normalize_talent_explanations(
    raw: object, refs: list[str]
) -> dict[str, tuple[list[str], list[str], list[str]]]:
    """Map ref -> (matched_skills, reasons, gaps); invalid output yields nothing."""
    try:
        parsed = LlmTalentExplanations.model_validate(raw)
    except ValidationError:
        return {}
    allowed, result = set(refs), {}
    for item in parsed.matches:
        if item.ref in allowed and item.ref not in result:
            result[item.ref] = (
                _short(item.matched_skills, MATCHED_SKILLS),
                _short(item.reasons, EXPLANATION_ITEMS),
                _short(item.gaps, EXPLANATION_ITEMS),
            )
    return result
