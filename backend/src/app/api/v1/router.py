from fastapi import APIRouter

from app.modules.accounts.router import router as accounts_router
from app.modules.ai_usage.router import router as ai_usage_router
from app.modules.applications.review_router import router as application_review_router
from app.modules.applications.router import router as applications_router
from app.modules.audit.router import router as audit_router
from app.modules.auth.router import router as auth_router
from app.modules.candidates.router import router as candidates_router
from app.modules.departments.router import router as departments_router
from app.modules.interviews.router import router as interviews_router
from app.modules.job_matching.router import router as job_matching_router
from app.modules.notifications.template_router import router as email_templates_router
from app.modules.probation.account_router import router as probation_account_router
from app.modules.probation.router import router as probation_router
from app.modules.probation.task_router import router as probation_task_router
from app.modules.recruitment.public_router import router as public_jobs_router
from app.modules.recruitment.router import router as recruitment_router
from app.modules.reports.router import router as reports_router
from app.modules.responses.router import router as responses_router
from app.modules.settings.router import router as settings_router
from app.modules.talent_pool.router import router as talent_pool_router

# Các router con dùng chung tiền tố /api/v1 do app gắn; quyền tuyển dụng được
# kiểm tra tại từng endpoint bằng HrPrincipal, không dựa vào menu frontend.
api_router = APIRouter()
for router in (
    ai_usage_router,
    auth_router,
    accounts_router,
    audit_router,
    candidates_router,
    departments_router,
    email_templates_router,
    applications_router,
    application_review_router,
    interviews_router,
    job_matching_router,
    probation_router,
    probation_account_router,
    probation_task_router,
    recruitment_router,
    public_jobs_router,
    reports_router,
    responses_router,
    settings_router,
    talent_pool_router,
):
    api_router.include_router(router)
