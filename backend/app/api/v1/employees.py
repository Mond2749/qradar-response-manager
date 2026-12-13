from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, UploadFile
from sqlalchemy import select

from ...database import DB
from ...models import Employee, Roster, Subject, Offense
from ...roster import Directory, read_sheet

router = APIRouter(prefix="/employees", tags=["가상 임직원 명단"])


@router.get("")
def employees(db: DB):
    directory = Directory(db)
    return [
        {"user_id": r.user_id, "user_name": r.user_name, "email": r.email,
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
