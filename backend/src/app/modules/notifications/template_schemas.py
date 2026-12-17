from datetime import datetime

from pydantic import BaseModel, Field


class TemplateContentIn(BaseModel):
    # Giới hạn nghiệp vụ (kèm tên biến) kiểm tra ở service; đây chỉ chặn payload quá lớn.
    subject: str = Field(max_length=2000)
    body: str = Field(max_length=100_000)


class TemplateUpdateIn(TemplateContentIn):
    expected_updated_at: datetime


class TemplateResetIn(BaseModel):
    expected_updated_at: datetime


class TemplateOut(BaseModel):
    code: str
    subject: str
    body: str
    variables: list[str]
    secret_variables: list[str]
    is_default: bool
    updated_at: datetime
    updated_by: str | None


class TemplateListOut(BaseModel):
    items: list[TemplateOut]


class TemplatePreviewOut(BaseModel):
    subject: str
    text_body: str
    html_body: str


class TemplateTestOut(BaseModel):
    status: str
