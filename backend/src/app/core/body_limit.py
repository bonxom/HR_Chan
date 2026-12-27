"""ASGI body guard for file uploads, applied before the multipart parser.

Limited routes: ``POST /api/v1/candidates/submissions`` (CV 5 MiB + 64 KiB of metadata),
the probation file uploads (task attachment, task submission: 10 MiB + 64 KiB), and the
probation plan draft / batch task routes (up to 4 or 3 files of 10 MiB + metadata).
The body is buffered up to the limit; a larger body, declared or streamed without
``Content-Length``, is answered with 413 without being parsed or logged.
"""

import json
import re

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.modules.candidates.documents import MAX_CV_BYTES

UPLOAD_PATH = "/api/v1/candidates/submissions"
METADATA_ALLOWANCE = 64 * 1024
MAX_BODY_BYTES = MAX_CV_BYTES + METADATA_ALLOWANCE
_BODY = json.dumps(
    {"error": {"code": "cv_too_large", "message": "Tệp CV vượt quá dung lượng tối đa 5 MB."}}
).encode()
PROBATION_FILE_BYTES = 10 * 1024 * 1024
PROBATION_MAX_BODY_BYTES = PROBATION_FILE_BYTES + METADATA_ALLOWANCE
PROBATION_PLAN_DRAFT_MAX_BODY_BYTES = 4 * PROBATION_FILE_BYTES + METADATA_ALLOWANCE
PROBATION_BATCH_MAX_BODY_BYTES = 3 * PROBATION_FILE_BYTES + 256 * 1024
PROBATION_UPLOADS = (
    (
        "POST",
        re.compile(r"^/api/v1/manager/probation-tasks/\d{1,19}/attachments$"),
        PROBATION_MAX_BODY_BYTES,
    ),
    (
        "PUT",
        re.compile(r"^/api/v1/trainee/probation-tasks/\d{1,19}/submission$"),
        PROBATION_MAX_BODY_BYTES,
    ),
    (
        "POST",
        re.compile(r"^/api/v1/manager/probations/\d{1,19}/plan-draft$"),
        PROBATION_PLAN_DRAFT_MAX_BODY_BYTES,
    ),
    (
        "POST",
        re.compile(r"^/api/v1/manager/probations/\d{1,19}/tasks/batch$"),
        PROBATION_BATCH_MAX_BODY_BYTES,
    ),
)
_PROBATION_BODY = json.dumps(
    {"error": {"code": "file_too_large", "message": "Tệp vượt quá dung lượng tối đa 10 MB."}}
).encode()


def _limit(method: str, path: str, cv_limit: int) -> tuple[int, bytes] | None:
    path = path.rstrip("/")
    if method == "POST" and path == UPLOAD_PATH:
        return cv_limit, _BODY
    for allowed, pattern, route_limit in PROBATION_UPLOADS:
        if method == allowed and pattern.match(path):
            return route_limit, _PROBATION_BODY
    return None


class UploadBodyLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int = MAX_BODY_BYTES) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        limit = (
            _limit(scope["method"], scope["path"], self.max_bytes)
            if scope["type"] == "http"
            else None
        )
        if limit is None:
            await self.app(scope, receive, send)
            return
        max_bytes, body = limit
        declared = dict(scope["headers"]).get(b"content-length")
        if declared is not None and (not declared.isdigit() or int(declared) > max_bytes):
            await self._reject(send, body)
            return
        buffered: list[Message] = []
        size = 0
        while True:
            message = await receive()
            buffered.append(message)
            if message["type"] != "http.request":
                break
            size += len(message.get("body", b""))
            if size > max_bytes:
                await self._reject(send, body)
                return
            if not message.get("more_body", False):
                break
        replay = iter(buffered)

        async def replaying_receive() -> Message:
            try:
                return next(replay)
            except StopIteration:
                return await receive()

        await self.app(scope, replaying_receive, send)

    @staticmethod
    async def _reject(send: Send, body: bytes = _BODY) -> None:
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"connection", b"close"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
