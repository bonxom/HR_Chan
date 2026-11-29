"""Synthetic CV/provider fixtures for real submission and screening transactions."""

from dataclasses import dataclass, field
from decimal import Decimal

from application_flow_support import (
    apply_cleanup,
    flow,
    flow_cleanup,
    flow_factory,
    frozen_clock,
    insert_open_job,
    last_otp,
    request_otp,
    submit,
    upload_ok,
)
from apply_support import insert_criteria_set
from cv_samples import make_pdf
from sqlalchemy import text

from app.modules.applications.screening_contracts import CriterionAssessment, ParsedCv

__all__ = ["apply_cleanup", "flow", "flow_cleanup", "flow_factory", "frozen_clock"]
CV_TEXT = "Python developer with SQL experience. Bachelor of engineering."


@dataclass
class ScriptedLLM:
    score: Decimal = Decimal("85.50")
    parse_calls: int = 0
    score_calls: int = 0
    errors: list[Exception] = field(default_factory=list)
    quote: str | None = "Python developer"

    async def parse_cv(self, content):
        self.parse_calls += 1
        assert "Python developer" in content
        assert "ung.vien@example.test" not in content
        return ParsedCv(education=[], skills=["Python", "SQL"], experience=[], certificates=[])

    async def score_cv(self, content, profile, criteria):
        self.score_calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return [
            CriterionAssessment(
                criterion_id=row.criterion_id,
                score=self.score,
                explanation="Supporting experience in the CV",
                evidence_quote=self.quote,
            )
            for row in criteria.criteria
        ]


async def queued_application(
    flow,
    session_factory,
    *,
    email="screening@example.test",
    mandatory_min_score=Decimal("70"),
    job=None,
):
    if job is None:
        job = await insert_open_job(session_factory)
        async with session_factory() as session:
            set_id = await insert_criteria_set(
                session, job_id=job.id, created_by=job.hr_id, version=2
            )
            await session.execute(
                text(
                    "INSERT INTO criteria "
                    "(criteria_set_id,name,description,is_mandatory,weight,min_score) "
                    "VALUES (:s,'Python','Python experience',true,60,:t),"
                    "(:s,'SQL','Database experience',false,40,NULL)"
                ),
                {"s": set_id, "t": mandatory_min_score},
            )
            await session.execute(
                text("UPDATE job_postings SET current_criteria_set_id=:s WHERE id=:j"),
                {"s": set_id, "j": job.id},
            )
            await session.commit()
    submission = await upload_ok(
        flow.client, email=email, file=("cv.pdf", make_pdf(CV_TEXT), "application/pdf")
    )
    response = await request_otp(flow.client, submission, job.id)
    assert response.status_code == 200, response.text
    response = await submit(flow.client, submission, job.id, last_otp(flow.email))
    assert response.status_code == 201, response.text
    return response.json()["application_id"]
