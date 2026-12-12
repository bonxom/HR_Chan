"""UC2.03 semantic job suggestions: ``POST /api/v1/public/job-matches``.

Contract: public multipart (``needs``, optional ``file``, ``captcha_token``). The CV is
validated, scanned and read in memory only. Response ``{status, items}``: ``ok`` lists at
most five OPEN, unexpired postings nearest to the rewritten query with a fit level,
reasons and missing requirements; ``no_match``/``fallback`` list the newest open postings.
Similarities and thresholds never appear in the response.
"""

from datetime import timedelta

import pytest
from application_flow_support import (
    apply_cleanup,
    close_job,
    error_code,
    field_errors,
    flow_cleanup,
    flow_factory,
    frozen_clock,
    insert_open_job,
    rows,
    scalar,
    set_deadline,
)
from cv_samples import PNG_BYTES, make_pdf
from job_match_support import FakeEmbedder, FakeJobMatchLlm
from sqlalchemy import text

from app.integrations.llm.screening import ScreeningProviderError
from app.modules.ai_usage.contracts import AiBudgetDenied
from app.modules.applications.screening_contracts import ReasonCode
from app.modules.job_matching.indexing import index_open_jobs
from app.modules.recruitment.service import company_today

pytestmark = pytest.mark.database

__all__ = ["apply_cleanup", "flow_cleanup", "flow_factory", "frozen_clock"]

URL = "/api/v1/public/job-matches"
NEEDS = "Mình tìm việc backend Python, PostgreSQL. Liên hệ an@example.test, 0912345678"
CV = (
    "Nguyễn Văn An\n"
    "Email: an.nguyen@example.test | SĐT: 0987 654 321\n"
    "Ngày sinh: 01/02/1998\n\n"
    "KINH NGHIỆM\n3 năm Python backend, PostgreSQL tại Công ty ABC.\n"
)


async def posting(session_factory, title, requirements, *, department="Phòng Kỹ thuật"):
    job = await insert_open_job(session_factory, title=title, department=department)
    async with session_factory.begin() as session:
        await session.execute(
            text("UPDATE job_postings SET requirements = :r WHERE id = :j"),
            {"r": requirements, "j": job.id},
        )
    return job


@pytest.fixture
async def jobs(flow_factory, session_factory):
    backend = await posting(session_factory, "Backend Developer", "Python, PostgreSQL, backend")
    accountant = await posting(
        session_factory, "Kế toán tổng hợp", "Kế toán, thuế, Excel", department="Phòng Tài chính"
    )
    marketing = await posting(
        session_factory, "Chuyên viên Marketing", "Marketing, SEO", department="Phòng Marketing"
    )
    return backend, accountant, marketing


async def app_with(flow_factory, *, llm=None, embedder=None, **kwargs):
    return await flow_factory(
        ai_adapters={"screening_llm": llm, "embedding_client": embedder}, **kwargs
    )


async def post(client, *, needs=NEEDS, file=None, captcha="captcha-pass"):
    data = {
        key: value for key, value in {"needs": needs, "captcha_token": captcha}.items() if value
    }
    files = {"file": file} if file is not None else None
    return await client.post(URL, data=data, files=files)


async def test_ranks_open_jobs_by_meaning_with_reasons_and_no_scores(
    flow_factory, session_factory, jobs
):
    backend, accountant, marketing = jobs
    embedder, llm = FakeEmbedder(), FakeJobMatchLlm()
    assert await index_open_jobs(session_factory, embedder) == 3
    app = await app_with(flow_factory, llm=llm, embedder=embedder)

    response = await post(app.client)

    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["status"] == "ok"
    first = body["items"][0]
    assert first["job_id"] == backend.id
    assert first["fit_level"] == "HIGH"
    assert first["reasons"] == ["Bạn có kỹ năng phù hợp với Backend Developer"]
    assert first["missing_requirements"] == ["Chứng chỉ AWS"]
    assert {item["job_id"] for item in body["items"]} <= {backend.id, accountant.id, marketing.id}
    dumped = response.text.lower()
    for leaked in ("score", "similarity", "threshold", "distance", "weight", "min_score"):
        assert leaked not in dumped
    # PII never reaches the AI agents.
    assert "an@example.test" not in repr(llm.contexts) and "0912345678" not in repr(llm.contexts)
    assert llm.explained[0]["jobs"][0]["ref"] == "J1"
    assert "id" not in llm.explained[0]["jobs"][0]
    assert embedder.calls[-1][1] == "query_embedding"


async def test_cv_is_read_in_memory_scrubbed_and_never_stored(flow_factory, session_factory, jobs):
    embedder, llm = FakeEmbedder(), FakeJobMatchLlm()
    await index_open_jobs(session_factory, embedder)
    app = await app_with(flow_factory, llm=llm, embedder=embedder)
    before = await scalar(session_factory, "SELECT count(*) FROM cv_submissions")

    response = await post(app.client, needs=None, file=("cv.pdf", make_pdf(CV), "application/pdf"))

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "ok"
    assert app.scanner.scanned, "CV must be scanned"
    sent = llm.contexts[0]
    assert "Python backend" in sent["cv"]
    for secret in ("Nguyễn Văn An", "an.nguyen@example.test", "0987 654 321", "01/02/1998"):
        assert secret not in repr(sent)
    assert await scalar(session_factory, "SELECT count(*) FROM cv_submissions") == before
    assert app.minio.raw_objects("hr-chan-cvs") == {}


async def test_only_open_unexpired_postings_are_suggested(flow_factory, session_factory, jobs):
    backend, accountant, marketing = jobs
    embedder = FakeEmbedder()
    await index_open_jobs(session_factory, embedder)
    await close_job(session_factory, backend.id)
    await set_deadline(session_factory, accountant.id, company_today() - timedelta(days=1))
    app = await app_with(flow_factory, llm=FakeJobMatchLlm(), embedder=embedder)

    body = (await post(app.client)).json()

    assert [item["job_id"] for item in body["items"]] == [marketing.id]


async def test_nothing_similar_enough_lists_open_jobs(flow_factory, session_factory, jobs):
    embedder = FakeEmbedder()
    await index_open_jobs(session_factory, embedder)
    llm = FakeJobMatchLlm(
        query={"skills": ["Lái xe"], "roles": ["Tài xế"], "search_text": "Tài xế xe tải"}
    )
    app = await app_with(flow_factory, llm=llm, embedder=embedder)

    body = (await post(app.client, needs="Tài xế xe tải")).json()

    assert body["status"] == "no_match"
    assert len(body["items"]) == 3
    assert all(item["fit_level"] is None and item["reasons"] == [] for item in body["items"])
    assert llm.explained == []


@pytest.mark.parametrize(
    "failure",
    [
        {
            "llm": FakeJobMatchLlm(
                rewrite_error=ScreeningProviderError(ReasonCode.PROVIDER_UNAVAILABLE)
            )
        },
        {"llm": FakeJobMatchLlm(rewrite_error=AiBudgetDenied())},
        {"llm": FakeJobMatchLlm(query={"skills": "not-a-list"})},
        {"llm": FakeJobMatchLlm(), "embedder": FakeEmbedder(AiBudgetDenied())},
        {"llm": None},
        {"llm": FakeJobMatchLlm(), "embedder": None},
    ],
    ids=["provider-error", "budget", "invalid-output", "embedding-error", "no-llm", "no-embed"],
)
async def test_ai_failures_fall_back_to_newest_open_jobs(
    flow_factory, session_factory, jobs, failure
):
    await index_open_jobs(session_factory, FakeEmbedder())
    adapters = {"llm": None, "embedder": FakeEmbedder(), **failure}
    app = await app_with(flow_factory, **adapters)

    response = await post(app.client)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "fallback"
    newest_first = [job.id for job in reversed(jobs)]
    assert [item["job_id"] for item in body["items"]] == newest_first
    assert all(item["fit_level"] is None for item in body["items"])


async def test_no_indexed_postings_falls_back(flow_factory, jobs):
    app = await app_with(flow_factory, llm=FakeJobMatchLlm(), embedder=FakeEmbedder())
    body = (await post(app.client)).json()
    assert body["status"] == "fallback" and len(body["items"]) == 3


async def test_failed_explanations_still_return_suggestions(flow_factory, session_factory, jobs):
    embedder = FakeEmbedder()
    await index_open_jobs(session_factory, embedder)
    llm = FakeJobMatchLlm(explain_error=ScreeningProviderError(ReasonCode.INVALID_AI_OUTPUT))
    app = await app_with(flow_factory, llm=llm, embedder=embedder)

    body = (await post(app.client)).json()

    assert body["status"] == "ok"
    assert body["items"][0]["fit_level"] == "HIGH"
    assert all(item["reasons"] == [] for item in body["items"])


async def test_input_validation(flow_factory, jobs):
    app = await app_with(flow_factory, llm=FakeJobMatchLlm(), embedder=FakeEmbedder())

    empty = await post(app.client, needs=None)
    assert empty.status_code == 422
    assert "needs" in field_errors(empty)

    too_long = await post(app.client, needs="x" * 1001)
    assert too_long.status_code == 422 and "needs" in field_errors(too_long)

    image = await post(app.client, file=("cv.png", PNG_BYTES, "image/png"))
    assert image.status_code == 415 and error_code(image) == "cv_unsupported_type"

    no_captcha = await post(app.client, captcha=None)
    assert no_captcha.status_code == 422 and "captcha_token" in field_errors(no_captcha)

    app.captcha.result = False
    rejected = await post(app.client)
    assert rejected.status_code == 422 and "captcha_token" in field_errors(rejected)


async def test_infected_cv_is_rejected(flow_factory, jobs):
    app = await app_with(flow_factory, llm=FakeJobMatchLlm(), embedder=FakeEmbedder())
    app.scanner.verdict = "INFECTED"
    response = await post(app.client, file=("cv.pdf", make_pdf(CV), "application/pdf"))
    assert response.status_code == 422 and "file" in field_errors(response)


async def test_rate_limited_per_ip(flow_factory, jobs):
    app = await app_with(flow_factory, client_ip="203.0.113.9")
    for _ in range(10):
        assert (await post(app.client)).status_code == 200
    blocked = await post(app.client)
    assert blocked.status_code == 429 and error_code(blocked) == "rate_limited"


async def test_worker_indexes_only_open_jobs_and_edits_clear_vectors(
    session_factory, flow_factory, jobs
):
    backend, accountant, marketing = jobs
    await close_job(session_factory, marketing.id)
    embedder = FakeEmbedder()
    assert await index_open_jobs(session_factory, embedder) == 2
    assert await index_open_jobs(session_factory, embedder) == 0
    assert all(operation == "job_embedding" for _, operation in embedder.calls)
    assert "Python, PostgreSQL, backend" in embedder.calls[0][0]
    indexed = await rows(
        session_factory, "SELECT id FROM job_postings WHERE embedding IS NOT NULL ORDER BY id"
    )
    assert [row.id for row in indexed] == [backend.id, accountant.id]

    failing = FakeEmbedder(ScreeningProviderError(ReasonCode.PROVIDER_UNAVAILABLE))
    async with session_factory.begin() as session:
        await session.execute(text("UPDATE job_postings SET embedding = NULL"))
    assert await index_open_jobs(session_factory, failing) == 0
