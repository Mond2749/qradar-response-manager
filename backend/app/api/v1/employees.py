from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from ...catalog import Name

from ...database import DB
from ...models import Employee, Roster, Subject, Offense
from ...roster import Directory, read_sheet

router = APIRouter(prefix="/employees", tags=["가상 임직원 명단"])


@router.get("")
def employees(db: DB):
    directory = Directory(db)
    return [
        {"id": r.id, "department": r.department, "user_id": r.user_id, "user_name": r.user_name, "email": r.email,
         "status": directory.resolve(r.user_id, r.user_name)[1]} for r in directory.rows
    ]


@router.post("/preview")
def preview(file: UploadFile, sheet: Annotated[str, Form()] = ""):
    sheets, selected, columns, rows = read_sheet(file, sheet)
    return {"sheets": sheets, "sheet": selected, "columns": columns, "sample": rows[:3], "count": len(rows)}


@router.post("/import")
def import_roster(db: DB, file: UploadFile, user_id: Annotated[str, Form()],
                  user_name: Annotated[str, Form()], email: Annotated[str, Form()],
                  sheet: Annotated[str, Form()] = ""):
    _, _, columns, rows = read_sheet(file, sheet)
    mapping = {"user_id": user_id, "user_name": user_name, "email": email}
    if len(set(mapping.values())) != 3 or not set(mapping.values()).issubset(columns):
        raise HTTPException(422, "서로 다른 3개의 열을 선택하세요.")
    roster = Roster(columns=mapping)
    db.add(roster)
    db.flush()
    for row in rows:
        values = dict(zip(columns, row))
        data = {key: values.get(column, "") for key, column in mapping.items()}
        if not data["user_id"] or not data["user_name"]:
            raise HTTPException(422, "사용자 ID 또는 이름이 비어 있는 행이 있습니다.")
        db.add(Employee(roster_id=roster.id, **data))
    directory = Directory(db)
    for subject in db.scalars(select(Subject).join(Offense).where(Offense.status == "수집 완료")):
        directory.apply(subject)
    return {"count": len(rows), "issues": sum(
        directory.resolve(r.user_id, r.user_name)[1] != "정상" for r in directory.rows
    )}


class EmployeeInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    @model_validator(mode="before")
    @classmethod
    def ignore_legacy_position(cls, data):
        if isinstance(data, dict):
            return {k:v for k,v in data.items() if k != "position"}
        return data

    user_id: Name
    user_name: Name
    department: str = Field("", max_length=150)
    email: str = Field("", max_length=254)


@router.post("", status_code=201)
@router.put("/{key}")
def save_employee(data: EmployeeInput, db: DB, key: int | None = None):
    directory = Directory(db)
    if key is not None:
        row = next((r for r in directory.rows if r.id == key), None)
        if row is None:
            raise HTTPException(409, "현재 명단을 다시 확인하세요.")
    else:
        if not directory.id:
            roster = Roster(columns={field: field for field in EmployeeInput.model_fields})
            db.add(roster)
            db.flush()
            directory.id = roster.id
        row = Employee(roster_id=directory.id)
    if any(r.id != key and r.user_id == data.user_id for r in directory.rows):
        raise HTTPException(409, "이미 등록한 사번입니다.")
    row.manual=True
    for field, value in data.model_dump().items():
        setattr(row, field, value)
    db.add(row)
    db.flush()
    current = Directory(db)
    if data.email and current.resolve(data.user_id, data.user_name)[1] != "정상":
        raise HTTPException(422, "이메일 형식 또는 중복을 확인하세요.")
    for subject in db.scalars(select(Subject).join(Offense).where(Offense.status == "수집 완료")):
        current.apply(subject)
    return {"id": row.id}
