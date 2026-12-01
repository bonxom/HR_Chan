"""Deterministic CV-to-job keyword matcher (UC2.03).

No model or network call: the score is the weighted share of a posting's keywords
found in the CV text, so results are reproducible and explainable. Technical terms
written without Vietnamese marks (Python, SQL, C#) count as single keywords;
Vietnamese text counts as two-syllable phrases ("kế toán", "báo cáo"), because single
syllables are too ambiguous. ``JobMatcher`` lets an LLM matcher replace this one later
without changing the API.
"""

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Protocol

# Trọng số theo nguồn: tên vị trí và tên tiêu chí phản ánh trực tiếp yêu cầu tuyển dụng.
TITLE_WEIGHT = 3
CRITERIA_WEIGHT = 3
REQUIREMENTS_WEIGHT = 2
DESCRIPTION_WEIGHT = 1
CRITERION_MATCH_SHARE = 0.5
MAX_REASONS = 3
MAX_TERMS_PER_REASON = 5

STOPWORDS = frozenset(
    # Hư từ tiếng Việt (đã bỏ dấu) và từ nối tiếng Anh: không mang nghĩa nghề nghiệp.
    "va co cac cua cho voi trong duoc mot nhung la toi ban se da dang khi thi nay do ve tai "
    "tu den theo hoac hay cung nhu de o len ra vao rat nhieu it nam thang ngay hang moi "
    "khong cung tren duoi sau truoc ma neu vi nen con chi bi "
    "and or the of with in to for a an on at is are be as by from this that it we you our "
    "your will can etc".split()
)
GENERIC_PHRASES = frozenset(
    # Cụm từ xuất hiện trong hầu hết tin tuyển dụng, không phân biệt vị trí.
    {
        "kinh nghiem",
        "thanh thao",
        "loi the",
        "ky nang",
        "lam viec",
        "uu tien",
        "toi thieu",
        "hieu biet",
        "kha nang",
        "cong viec",
        "ung vien",
        "yeu cau",
    }
)
_SEGMENT = re.compile(r"[,.;:!?()\[\]{}/\\|\n\r\t\"'“”‘’•·–—-]+")
_TOKEN = re.compile(r"[^\W_][\w+#]*", re.UNICODE)


def normalize(text: str) -> str:
    """Lower-case and strip Vietnamese marks ("Kế Toán Đường" -> "ke toan duong")."""
    decomposed = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    stripped = "".join(char for char in decomposed if unicodedata.category(char) != "Mn")
    return " ".join(stripped.lower().split())


@dataclass(frozen=True)
class JobProfile:
    id: int
    title: str
    criteria: tuple[str, ...]
    requirements: str | None
    description: str | None


@dataclass(frozen=True)
class JobMatch:
    job_id: int
    score: int
    reasons: tuple[str, ...]


class JobMatcher(Protocol):
    def match(self, cv_text: str, jobs: Sequence[JobProfile]) -> list[JobMatch]: ...


@dataclass(frozen=True)
class _Keyword:
    key: str
    surface: str
    is_term: bool  # True: technical/ASCII term; False: Vietnamese phrase


def _phrases(run: list[tuple[str, str]]) -> list[_Keyword]:
    """Two-syllable phrases from consecutive Vietnamese syllables (normalized, surface)."""
    found = []
    for (first, first_surface), (second, second_surface) in zip(run, run[1:], strict=False):
        key = f"{first} {second}"
        if first in STOPWORDS or second in STOPWORDS or key in GENERIC_PHRASES:
            continue
        found.append(_Keyword(key, f"{first_surface} {second_surface}", False))
    return found


def _keywords(text: str | None) -> list[_Keyword]:
    """Keywords in reading order: ASCII terms and two-syllable Vietnamese phrases."""
    found: list[_Keyword] = []
    for segment in _SEGMENT.split(text or ""):
        run: list[tuple[str, str]] = []
        for raw in _TOKEN.findall(segment):
            key = normalize(raw)
            if not raw.isascii():
                run.append((key, raw))
                continue
            found.extend(_phrases(run))
            run = []
            if not raw.isdigit() and len(key) >= 2 and key not in STOPWORDS:
                found.append(_Keyword(key, raw, True))
        found.extend(_phrases(run))
    return found


def _cv_index(cv_text: str) -> set[str]:
    """Every normalized token and adjacent token pair of the CV."""
    index: set[str] = set()
    for segment in _SEGMENT.split(cv_text):
        tokens = [normalize(raw) for raw in _TOKEN.findall(segment)]
        index.update(tokens)
        index.update(f"{first} {second}" for first, second in zip(tokens, tokens[1:], strict=False))
    return index


def _join(items: Iterable[str]) -> str:
    return ", ".join(items)


class KeywordJobMatcher:
    def match(self, cv_text: str, jobs: Sequence[JobProfile]) -> list[JobMatch]:
        index = _cv_index(cv_text)
        return [self._match_one(index, job) for job in jobs]

    def _match_one(self, index: set[str], job: JobProfile) -> JobMatch:
        weights: dict[str, int] = {}
        keywords: dict[str, _Keyword] = {}
        sources = [(job.title, TITLE_WEIGHT)]
        sources += [(name, CRITERIA_WEIGHT) for name in job.criteria]
        sources += [(job.requirements, REQUIREMENTS_WEIGHT), (job.description, DESCRIPTION_WEIGHT)]
        for text, weight in sources:
            for keyword in _keywords(text):
                keywords.setdefault(keyword.key, keyword)
                weights[keyword.key] = max(weights.get(keyword.key, 0), weight)

        total = sum(weights.values())
        if total == 0 or not index:
            return JobMatch(job.id, 0, ())
        matched = [key for key in keywords if key in index]
        score = round(100 * sum(weights[key] for key in matched) / total)

        ranked = sorted(matched, key=lambda key: -weights[key])  # sorted() giữ thứ tự xuất hiện
        terms = [keywords[key].surface for key in ranked if keywords[key].is_term]
        phrases = [keywords[key].surface.lower() for key in ranked if not keywords[key].is_term]
        reasons: list[str] = []
        if terms:
            reasons.append("Khớp kỹ năng: " + _join(terms[:MAX_TERMS_PER_REASON]))
        for name in job.criteria:
            own = {keyword.key for keyword in _keywords(name)}
            if own and len(own & index) >= CRITERION_MATCH_SHARE * len(own):
                reasons.append(f"Khớp tiêu chí: {name}")
        if phrases and len(reasons) < MAX_REASONS:
            reasons.append("Khớp nội dung: " + _join(phrases[:MAX_TERMS_PER_REASON]))
        return JobMatch(job.id, score, tuple(reasons[:MAX_REASONS]))
