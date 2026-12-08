"""
Employee Resource Group join requests.

  POST /api/erg/requests            employee asks to join a group (one open request per group)
  GET  /api/erg/requests/mine       the signed-in employee's requests (shows "Request sent" on Home)
  GET  /api/erg/requests            admins: list requests, ?status=pending
  POST /api/erg/requests/{id}/decide  admins: {"status": "approved" | "declined"}

Register in app/main.py:
    from .routes_erg import router as erg_router
    app.include_router(erg_router)
Create the table with backend/sql/erg_requests.sql (or `python -m app.init_db`).
"""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, String, Text, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from .db import Base, get_db
from .sessions import SessionState, log_event, require_role, require_session, utcnow

router = APIRouter(prefix="/api/erg", tags=["erg"])
BigId = BigInteger().with_variant(Integer, "sqlite")
STATUSES = ("pending", "approved", "declined")


class ErgRequest(Base):
    __tablename__ = "erg_requests"

    id: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    group_id: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    group_name: Mapped[str] = mapped_column(String(160), nullable=False)
    message: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), default="pending", nullable=False)
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)


class RequestIn(BaseModel):
    groupId: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    groupName: str = Field(min_length=1, max_length=160)
    message: str = Field(default="", max_length=500)


class DecisionIn(BaseModel):
    status: str = Field(pattern="^(approved|declined)$")


def out(r: ErgRequest) -> dict:
    return {"id": r.id, "groupId": r.group_id, "groupName": r.group_name, "message": r.message,
            "status": r.status, "createdAt": r.created_at.isoformat() + "Z" if r.created_at else None}


@router.post("/requests")
def create_request(body: RequestIn, state: SessionState = Depends(require_session), db: Session = Depends(get_db)):
    existing = db.scalar(select(ErgRequest).where(
        ErgRequest.user_id == state.user.id, ErgRequest.group_id == body.groupId, ErgRequest.status != "declined"))
    if existing:
        return out(existing)  # already asked (or already a member): don't create duplicates
    r = ErgRequest(user_id=state.user.id, group_id=body.groupId, group_name=body.groupName.strip(),
                   message=body.message.strip() or None, status="pending")
    db.add(r)
    log_event(db, None, "erg_request", user_id=state.user.id, email=state.user.email, detail=body.groupName[:200])
    db.commit()
    db.refresh(r)
    return out(r)


@router.get("/requests/mine")
def my_requests(state: SessionState = Depends(require_session), db: Session = Depends(get_db)):
    rows = db.scalars(select(ErgRequest).where(ErgRequest.user_id == state.user.id).order_by(ErgRequest.created_at.desc()))
    latest: dict[str, ErgRequest] = {}
    for r in rows:
        latest.setdefault(r.group_id, r)
    return {"requests": [out(r) for r in latest.values()]}


@router.get("/requests")
def list_requests(status: str | None = None, _: SessionState = Depends(require_role("admin", "super_admin")),
                  db: Session = Depends(get_db)):
    q = select(ErgRequest).order_by(ErgRequest.created_at.desc())
    if status in STATUSES:
        q = q.where(ErgRequest.status == status)
    return {"requests": [out(r) for r in db.scalars(q).all()]}


@router.post("/requests/{req_id}/decide")
def decide(req_id: int, body: DecisionIn, state: SessionState = Depends(require_role("admin", "super_admin")),
           db: Session = Depends(get_db)):
    r = db.get(ErgRequest, req_id)
    if not r:
        raise HTTPException(status_code=404)
    r.status, r.decided_by, r.decided_at = body.status, state.user.id, utcnow()
    db.commit()
    return out(r)