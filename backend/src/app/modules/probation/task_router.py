"""Probation round D1 routes: manager (DEPT_MANAGER) and trainee (PROBATION).

Ownership (manager_id / trainee_id of the probation) is checked in the service; another
manager's or trainee's probation answers 404 so its existence is not revealed.
"""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Path, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError

from app.core.adapters import get_llm, get_probation_scanner, get_probation_storage
from app.core.exceptions import AppError
from app.core.security import Principal, SettingsDep, require_role
from app.db.session import SessionDep, SessionFactoryDep
from app.modules.accounts.rules import EmployeeRole
from app.modules.probation import files
from app.modules.probation.conclusion_service import ProbationConclusionService
from app.modules.probation.plan_service import ProbationPlanService
from app.modules.probation.schemas import (
    PLAN_REFERENCES_MAX,
    BatchTasksIn,
    ConclusionIn,
    PlanDraftOut,
    ReviewIn,
    TaskDeleteIn,
    TaskIn,
    TaskUpdateIn,
)
from app.modules.probation.task_service import ProbationTaskService, SubmissionForm

router = APIRouter(tags=["probation-tasks"])

Id = Annotated[int, Path(ge=1, le=9_223_372_036_854_775_807)]
Index = Annotated[int, Path(ge=0, le=99)]
ManagerPrincipal = Annotated[Principal, Depends(require_role(EmployeeRole.DEPT_MANAGER))]
TraineePrincipal = Annotated[Principal, Depends(require_role(EmployeeRole.PROBATION))]
Storage = Annotated[object, Depends(get_probation_storage)]
Scanner = Annotated[object, Depends(get_probation_scanner)]
NO_STORE = "private, no-store"
OptionalForm = Annotated[str | None, Form()]


def file_response(data: bytes, file_name: str, mime_type: str) -> Response:
    return Response(
        content=data,
        media_type=mime_type,
        headers={
            "Content-Disposition": files.content_disposition(file_name),
            "Cache-Control": NO_STORE,
            "X-Content-Type-Options": "nosniff",
        },
    )


# ---- manager ---------------------------------------------------------------------------


@router.get("/manager/probations")
async def manager_probations(
    principal: ManagerPrincipal, session: SessionDep, settings: SettingsDep, response: Response
):
    response.headers["Cache-Control"] = NO_STORE
    return await ProbationTaskService(session, settings).list_for_manager(principal.account_id)


@router.get("/manager/probations/{probation_id}")
async def manager_probation(
    probation_id: Id,
    principal: ManagerPrincipal,
    session: SessionDep,
    settings: SettingsDep,
    response: Response,
):
    response.headers["Cache-Control"] = NO_STORE
    return await ProbationTaskService(session, settings).detail(
        probation_id, manager_id=principal.account_id
    )


@router.post("/manager/probations/{probation_id}/tasks", status_code=201)
async def create_task(
    probation_id: Id,
    payload: TaskIn,
    principal: ManagerPrincipal,
    session: SessionDep,
    settings: SettingsDep,
):
    return await ProbationTaskService(session, settings).create_task(
        probation_id, principal.account_id, payload
    )


async def _upload(file: UploadFile) -> tuple[str, bytes]:
    return files.clean_file_name(file.filename), await file.read(files.MAX_FILE_BYTES + 1)


async def _read_references(
    reference_files: list[UploadFile] | None,
) -> list[tuple[str, bytes]]:
    uploads = reference_files or []
    if len(uploads) > PLAN_REFERENCES_MAX:
        raise AppError("Tối đa 3 tài liệu tham khảo", 422, "too_many_references")
    return [await _upload(file) for file in uploads]


@router.post("/manager/probations/{probation_id}/plan-draft", response_model=PlanDraftOut)
async def draft_plan(
    probation_id: Id,
    principal: ManagerPrincipal,
    session: SessionDep,
    settings: SettingsDep,
    response: Response,
    scanner: Scanner,
    deadline: Annotated[date, Form()],
    plan_file: Annotated[UploadFile, File()],
    reference_files: Annotated[list[UploadFile] | None, File()] = None,
    llm=Depends(get_llm),  # noqa: B008
):
    # Bản nháp và tệp không được lưu: quản lý chỉnh sửa rồi giao qua /tasks/batch.
    response.headers["Cache-Control"] = NO_STORE
    return await ProbationPlanService(session, settings, llm).draft(
        probation_id,
        principal.account_id,
        deadline=deadline,
        plan_file=await _upload(plan_file),
        reference_files=await _read_references(reference_files),
        scanner=scanner,
    )


@router.post("/manager/probations/{probation_id}/tasks/batch", status_code=201)
async def create_tasks(
    probation_id: Id,
    principal: ManagerPrincipal,
    session: SessionDep,
    session_factory: SessionFactoryDep,
    settings: SettingsDep,
    storage: Storage,
    scanner: Scanner,
    payload: Annotated[str, Form(max_length=200_000)],
    reference_files: Annotated[list[UploadFile] | None, File()] = None,
):
    try:
        body = BatchTasksIn.model_validate_json(payload)
    except ValidationError as exc:
        errors = exc.errors(include_url=False, include_context=False, include_input=False)
        raise RequestValidationError(
            [{**error, "loc": ("body", "payload", *error["loc"])} for error in errors]
        ) from None
    service = ProbationTaskService(session, settings, session_factory=session_factory)
    return await service.create_tasks(
        probation_id,
        principal.account_id,
        body.tasks,
        await _read_references(reference_files),
        storage=storage,
        scanner=scanner,
    )


@router.patch("/manager/probation-tasks/{task_id}")
async def update_task(
    task_id: Id,
    payload: TaskUpdateIn,
    principal: ManagerPrincipal,
    session: SessionDep,
    settings: SettingsDep,
):
    return await ProbationTaskService(session, settings).update_task(
        task_id, principal.account_id, payload
    )


@router.delete("/manager/probation-tasks/{task_id}", status_code=204)
async def delete_task(
    task_id: Id,
    payload: TaskDeleteIn,
    principal: ManagerPrincipal,
    session: SessionDep,
    settings: SettingsDep,
):
    await ProbationTaskService(session, settings).delete_task(
        task_id, principal.account_id, payload
    )
    return Response(status_code=204)


@router.post("/manager/probation-tasks/{task_id}/attachments", status_code=201)
async def add_attachment(
    task_id: Id,
    principal: ManagerPrincipal,
    session: SessionDep,
    session_factory: SessionFactoryDep,
    settings: SettingsDep,
    storage: Storage,
    scanner: Scanner,
    file: Annotated[UploadFile | None, File()] = None,
):
    data = await file.read(files.MAX_FILE_BYTES + 1) if file is not None else None
    service = ProbationTaskService(session, settings, session_factory=session_factory)
    return await service.add_attachment(
        task_id,
        principal.account_id,
        data,
        file.filename if file is not None else None,
        storage=storage,
        scanner=scanner,
    )


@router.delete("/manager/probation-tasks/{task_id}/attachments/{index}")
async def remove_attachment(
    task_id: Id,
    index: Index,
    principal: ManagerPrincipal,
    session: SessionDep,
    settings: SettingsDep,
    storage: Storage,
):
    return await ProbationTaskService(session, settings).remove_attachment(
        task_id, principal.account_id, index, storage=storage
    )


@router.get("/manager/probation-tasks/{task_id}/attachments/{index}")
async def manager_attachment(
    task_id: Id,
    index: Index,
    principal: ManagerPrincipal,
    session: SessionDep,
    settings: SettingsDep,
    storage: Storage,
):
    data, name, mime = await ProbationTaskService(session, settings).attachment(
        task_id, index, storage, manager_id=principal.account_id
    )
    return file_response(data, name, mime)


@router.get("/manager/probation-tasks/{task_id}/submission/file")
async def manager_submission_file(
    task_id: Id,
    principal: ManagerPrincipal,
    session: SessionDep,
    settings: SettingsDep,
    storage: Storage,
):
    data, name, mime = await ProbationTaskService(session, settings).submission_file(
        task_id, storage, manager_id=principal.account_id
    )
    return file_response(data, name, mime)


@router.post("/manager/probation-tasks/{task_id}/review")
async def review_submission(
    task_id: Id,
    payload: ReviewIn,
    principal: ManagerPrincipal,
    session: SessionDep,
    settings: SettingsDep,
):
    return await ProbationTaskService(session, settings).review(
        task_id, principal.account_id, payload
    )


@router.post("/manager/probations/{probation_id}/conclusion")
async def conclude_probation(
    probation_id: Id,
    payload: ConclusionIn,
    principal: ManagerPrincipal,
    session: SessionDep,
    settings: SettingsDep,
):
    return await ProbationConclusionService(session, settings).conclude(
        probation_id, principal.account_id, payload
    )


# ---- trainee ---------------------------------------------------------------------------


@router.get("/trainee/probation")
async def trainee_probation(
    principal: TraineePrincipal, session: SessionDep, settings: SettingsDep, response: Response
):
    response.headers["Cache-Control"] = NO_STORE
    return await ProbationTaskService(session, settings).detail(trainee_id=principal.account_id)


@router.put("/trainee/probation-tasks/{task_id}/submission")
async def submit_task(
    task_id: Id,
    principal: TraineePrincipal,
    session: SessionDep,
    session_factory: SessionFactoryDep,
    settings: SettingsDep,
    storage: Storage,
    scanner: Scanner,
    link: OptionalForm = None,
    note: OptionalForm = None,
    revision: Annotated[int | None, Form(ge=1, le=32767)] = None,
    remove_file: Annotated[bool, Form()] = False,
    file: Annotated[UploadFile | None, File()] = None,
):
    data = await file.read(files.MAX_FILE_BYTES + 1) if file is not None else None
    form = SubmissionForm(
        link=link,
        note=note,
        revision=revision,
        data=data or None,
        file_name=file.filename if file is not None else None,
        remove_file=remove_file,
    )
    return await ProbationTaskService(session, settings, session_factory=session_factory).submit(
        task_id, principal.account_id, form, storage=storage, scanner=scanner
    )


@router.get("/trainee/probation-tasks/{task_id}/submission/file")
async def trainee_submission_file(
    task_id: Id,
    principal: TraineePrincipal,
    session: SessionDep,
    settings: SettingsDep,
    storage: Storage,
):
    data, name, mime = await ProbationTaskService(session, settings).submission_file(
        task_id, storage, trainee_id=principal.account_id
    )
    return file_response(data, name, mime)


@router.get("/trainee/probation-tasks/{task_id}/attachments/{index}")
async def trainee_attachment(
    task_id: Id,
    index: Index,
    principal: TraineePrincipal,
    session: SessionDep,
    settings: SettingsDep,
    storage: Storage,
):
    data, name, mime = await ProbationTaskService(session, settings).attachment(
        task_id, index, storage, trainee_id=principal.account_id
    )
    return file_response(data, name, mime)
