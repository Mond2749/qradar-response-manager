import re
from collections import Counter, defaultdict
from io import BytesIO
from zipfile import ZipFile

from fastapi import HTTPException
from openpyxl import load_workbook
from sqlalchemy import func, select

from .models import Employee, Roster


class Directory:
    def __init__(self, db):
        self.id = db.scalar(select(func.max(Roster.id)))
        self.rows = db.scalars(select(Employee).filter_by(roster_id=self.id).order_by(Employee.id)).all()
        self.index = defaultdict(list)
        for row in self.rows:
            self.index[row.user_id].append(row)
        self.emails = Counter(r.email.casefold() for r in self.rows if r.email)

    def profile(self, uid, name):
        matches = self.index.get(uid, [])
        employee = matches[0] if len(matches) == 1 and matches[0].user_name == name else None
        return {"user_name": name, "email": self.resolve(uid, name)[0] or "",
                "department": employee.department if employee else "",
                "position": employee.position if employee else ""}

    def resolve(self, uid, name):
        matches = self.index.get(uid, [])
        if not uid or not name or not matches:
            return None, "미매핑"
        if len(matches) != 1:
            return None, "후보 중복"
        row = matches[0]
        if row.user_name != name:
            return None, "이름 불일치"
        if not row.email:
            return None, "이메일 누락"
        if not re.fullmatch(r"[^\s@,;<>]+@[^\s@,;<>]+\.[^\s@,;<>]+", row.email):
            return None, "이메일 오류"
        if self.emails[row.email.casefold()] > 1:
            return None, "이메일 중복"
        return row.email, "정상"

    def apply(self, subject):
        subject.roster_id = self.id
        subject.email, subject.status = self.resolve(subject.user_id, subject.user_name)


def read_sheet(upload, sheet):
    try:
        data = upload.file.read(5_000_001)
        if len(data) > 5_000_000:
            raise HTTPException(413, "파일은 5MB까지 지원합니다.")
        with ZipFile(BytesIO(data)) as archive:
            if sum(entry.file_size for entry in archive.infolist()) > 30_000_000:
                raise HTTPException(413, "압축 해제 후 30MB 이하의 파일을 선택하세요.")
        book = load_workbook(BytesIO(data), read_only=True, keep_links=False)
        try:
            ws = book[sheet] if sheet else book.worksheets[0]
            if (ws.max_column or 0) > 100 or (ws.max_row or 0) > 10001:
                raise HTTPException(422, "최대 100열, 데이터 10,000행까지 지원합니다.")
            rows = []
            # 잘못된 시트 크기 정보 때문에 뒤쪽 중복 행이 누락되지 않게 한다.
            ws.reset_dimensions()
            for i, cells in enumerate(ws.iter_rows()):
                if i > 10000 or len(cells) > 100 or any(c.data_type == "f" for c in cells):
                    raise HTTPException(422, "행·열 제한을 확인하고 수식은 값으로 변환하세요.")
                values = [str(c.value).strip() if c.value is not None else "" for c in cells]
                if any(values):
                    rows.append(values)
            if len(rows) < 2:
                raise HTTPException(422, "열 제목과 데이터가 필요합니다.")
            columns = rows.pop(0)
            if not all(columns) or len(set(columns)) != len(columns):
                raise HTTPException(422, "열 제목이 비어 있거나 중복됩니다.")
            return book.sheetnames, ws.title, columns, rows
        finally:
            book.close()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, "유효한 .xlsx 파일과 시트를 선택하세요.") from exc
