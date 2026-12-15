from pydantic import BaseModel, Field


class DepartmentNameIn(BaseModel):
    name: str = Field(min_length=1, max_length=150)


class DepartmentOut(BaseModel):
    id: int
    name: str
    is_active: bool
