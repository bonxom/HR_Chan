"""Deterministic keyword matcher behind UC2.03 job recommendations."""

from app.modules.recommendations.matching import JobProfile, KeywordJobMatcher, normalize

BACKEND = JobProfile(
    id=1,
    title="Lập trình viên Backend Python",
    criteria=("Kinh nghiệm Python", "Cơ sở dữ liệu SQL"),
    requirements="Thành thạo Python, FastAPI, PostgreSQL. Biết Docker là lợi thế.",
    description="Phát triển API cho hệ thống tuyển dụng.",
)
ACCOUNTANT = JobProfile(
    id=2,
    title="Kế toán tổng hợp",
    criteria=("Nghiệp vụ kế toán",),
    requirements="Thành thạo Excel, MISA, báo cáo thuế.",
    description="Lập báo cáo tài chính hằng tháng.",
)

CV = """Nguyễn Văn A - Backend developer
Kỹ năng: Python, FastAPI, PostgreSQL, Git.
3 năm kinh nghiệm python, thiết kế cơ sở dữ liệu."""


def test_normalize_strips_vietnamese_marks_and_case():
    assert normalize("Kế Toán Đường") == "ke toan duong"
    assert normalize("C++ và C#") == "c++ va c#"


def test_ranks_relevant_job_above_unrelated_one():
    matches = {m.job_id: m for m in KeywordJobMatcher().match(CV, [BACKEND, ACCOUNTANT])}

    assert matches[1].score > matches[2].score
    assert 0 <= matches[2].score <= matches[1].score <= 100
    assert matches[2].score < 20


def test_reasons_name_matched_skills_and_criteria_in_original_form():
    match = KeywordJobMatcher().match(CV, [BACKEND])[0]

    skills = next(reason for reason in match.reasons if reason.startswith("Khớp kỹ năng:"))
    assert "Python" in skills and "FastAPI" in skills and "PostgreSQL" in skills
    assert "Docker" not in skills
    assert "Khớp tiêu chí: Kinh nghiệm Python" in match.reasons
    assert len(match.reasons) <= 3


def test_vietnamese_phrases_match_without_marks_but_common_words_do_not_count():
    cv = "toi co kinh nghiem lam bao cao thue va bao cao tai chinh"
    noisy = "và có các của cho với trong được một những là"

    assert KeywordJobMatcher().match(cv, [ACCOUNTANT])[0].score > 0
    assert KeywordJobMatcher().match(noisy, [ACCOUNTANT])[0].score == 0


def test_full_match_scores_100_and_empty_cv_scores_0():
    job = JobProfile(id=3, title="Python", criteria=(), requirements=None, description=None)

    assert KeywordJobMatcher().match("Python developer", [job])[0].score == 100
    empty = KeywordJobMatcher().match("", [job])[0]
    assert empty.score == 0 and empty.reasons == ()


def test_job_without_keywords_scores_0():
    job = JobProfile(id=4, title="và", criteria=(), requirements="", description=None)

    assert KeywordJobMatcher().match(CV, [job])[0].score == 0
