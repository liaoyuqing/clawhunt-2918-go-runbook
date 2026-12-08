"""演练示例服务：覆盖切换冒烟 6 条链路的最小后端。

约定：配置与密钥只从环境变量读取；金额以分存整数；软删除用 deleted_at。
mock 对接点：微信 code2session、短信、支付、客户 CRM 均由本服务内置桩实现，替换点见 README。
"""

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth import derive_openid, hash_password, make_token, verify_token
from app.config import settings
from app.db import get_session, redis_client
from app.models import AuditLog, Event, KbDocument, Member, MiniappSession, Opportunity, Registration, User

app = FastAPI(title="member-space-switch-demo", version=settings.build_tag)

FREEZE_KEY = f"claw:freeze:{settings.role}"
MAINTENANCE_KEY = "claw:maintenance"
MUTATING = {"POST", "PUT", "PATCH", "DELETE"}

MAINTENANCE_HTML = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>系统维护中</title></head><body style="font-family:sans-serif;text-align:center;padding-top:12vh">
<h1>系统维护中</h1><p>会员空间平台正在进行版本切换，预计 06:00 前恢复。</p>
<p>给您带来不便，敬请谅解。</p></body></html>"""


def probe_ok(x_internal_probe: str | None) -> bool:
    return bool(x_internal_probe) and x_internal_probe == settings.probe_token


@app.middleware("http")
async def maintenance_and_freeze(request: Request, call_next):
    probe = probe_ok(request.headers.get("x-internal-probe"))
    try:
        maintenance = redis_client.get(MAINTENANCE_KEY) is not None
        frozen = redis_client.get(FREEZE_KEY) is not None
    except Exception:
        maintenance, frozen = False, False

    if maintenance and not probe and request.url.path != "/healthz":
        if request.url.path.startswith("/api/"):
            return JSONResponse({"detail": "maintenance", "restore_at": "06:00"}, status_code=503)
        return HTMLResponse(MAINTENANCE_HTML, status_code=503)

    if frozen and request.method in MUTATING and request.url.path.startswith("/api/v1/"):
        return JSONResponse({"detail": "write_frozen", "env": settings.role}, status_code=423)

    return await call_next(request)


def current_user(authorization: str | None = Header(default=None)) -> dict:
    token = None
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:]
    payload = verify_token(token)
    if not payload:
        raise HTTPException(status_code=401, detail="invalid_token")
    return payload


@app.get("/healthz")
def healthz(session: Session = Depends(get_session)):
    db_ok = True
    try:
        session.execute(text("select 1"))
    except SQLAlchemyError:
        db_ok = False
    redis_ok = True
    try:
        redis_client.ping()
    except Exception:
        redis_ok = False
    body = {
        "status": "ok" if (db_ok and redis_ok) else "degraded",
        "tag": settings.build_tag,
        "role": settings.role,
        "db": db_ok,
        "redis": redis_ok,
    }
    return JSONResponse(body, status_code=200 if body["status"] == "ok" else 503)


@app.get("/")
def landing():
    return {"service": "member-space-switch-demo", "tag": settings.build_tag, "role": settings.role}


@app.post("/api/v1/auth/login")
def login(body: dict, session: Session = Depends(get_session)):
    login_name = (body or {}).get("login_name") or ""
    password = (body or {}).get("password") or ""
    user = session.scalar(select(User).where(User.login_name == login_name, User.deleted_at.is_(None)))
    if not user or not user.is_active or hash_password(password, user.salt) != user.password_hash:
        raise HTTPException(status_code=401, detail="bad_credentials")
    member = session.scalar(select(Member).where(Member.member_no == "M-0001", Member.deleted_at.is_(None)))
    token = make_token(user.login_name, user.role)
    return {"token": token, "role": user.role, "member_id": str(member.id) if member else None}


@app.get("/api/v1/members/{member_id}")
def get_member(member_id: str, user: dict = Depends(current_user), session: Session = Depends(get_session)):
    try:
        member = session.get(Member, uuid.UUID(member_id))
    except ValueError:
        raise HTTPException(status_code=422, detail="bad_uuid")
    if not member or member.deleted_at is not None:
        raise HTTPException(status_code=404, detail="member_not_found")
    return {
        "id": str(member.id),
        "org_id": str(member.org_id),
        "site_id": str(member.site_id),
        "member_no": member.member_no,
        "name": member.name,
        "phone_masked": member.phone_masked,
        "company": member.company,
        "tier": member.tier,
        "status": member.status,
        "updated_at": member.updated_at.isoformat(),
    }


@app.post("/api/v1/events/{event_id}/registrations", status_code=201)
def create_registration(event_id: str, body: dict, user: dict = Depends(current_user), session: Session = Depends(get_session)):
    try:
        event = session.get(Event, uuid.UUID(event_id))
        member = session.get(Member, uuid.UUID((body or {}).get("member_id", "")))
    except ValueError:
        raise HTTPException(status_code=422, detail="bad_uuid")
    if not event or event.deleted_at is not None:
        raise HTTPException(status_code=404, detail="event_not_found")
    if not member or member.deleted_at is not None:
        raise HTTPException(status_code=404, detail="member_not_found")
    seat_count = int((body or {}).get("seat_count", 1))
    if seat_count < 1 or seat_count > 5:
        raise HTTPException(status_code=422, detail="seat_count_out_of_range")
    taken = session.scalar(
        select(func.coalesce(func.sum(Registration.seat_count), 0)).where(
            Registration.event_id == event.id, Registration.status == "confirmed", Registration.deleted_at.is_(None)
        )
    )
    if taken + seat_count > event.capacity:
        raise HTTPException(status_code=409, detail="event_full")
    registration = Registration(
        event_id=event.id,
        member_id=member.id,
        seat_count=seat_count,
        fee_cents=event.fee_cents * seat_count,
        status="confirmed",
        org_id=event.org_id,
        site_id=event.site_id,
        created_by=user["sub"],
    )
    session.add(registration)
    session.commit()
    return {
        "id": str(registration.id),
        "event_id": str(event.id),
        "seat_count": seat_count,
        "fee_cents": registration.fee_cents,
        "status": registration.status,
    }


TRANSITIONS = {"lead": {"qualified"}, "qualified": {"proposal"}, "proposal": {"won", "lost"}}


@app.post("/api/v1/opportunities/{opportunity_id}/transitions")
def transition_opportunity(opportunity_id: str, body: dict, user: dict = Depends(current_user), session: Session = Depends(get_session)):
    try:
        opp = session.get(Opportunity, uuid.UUID(opportunity_id))
    except ValueError:
        raise HTTPException(status_code=422, detail="bad_uuid")
    if not opp or opp.deleted_at is not None:
        raise HTTPException(status_code=404, detail="opportunity_not_found")
    to_stage = (body or {}).get("to_stage")
    if to_stage not in TRANSITIONS.get(opp.stage, set()):
        raise HTTPException(status_code=409, detail=f"invalid_transition:{opp.stage}->{to_stage}")
    opp.stage = to_stage
    opp.updated_at = datetime.now(timezone.utc)
    session.add(AuditLog(actor=user["sub"], action="opportunity.transition", payload={"id": str(opp.id), "to": to_stage}))
    session.commit()
    return {"id": str(opp.id), "stage": opp.stage, "amount_cents": opp.amount_cents}


@app.get("/api/v1/knowledge/search")
def knowledge_search(q: str = "", vec: str = "", limit: int = 5, user: dict = Depends(current_user), session: Session = Depends(get_session)):
    limit = max(1, min(limit, 20))
    if vec:
        try:
            values = [float(x) for x in vec.split(",")][:3]
            literal = "[" + ",".join(f"{v:.6f}" for v in values) + "]"
        except ValueError:
            raise HTTPException(status_code=422, detail="bad_vector")
        rows = session.execute(
            text(
                "select id, title, category, 1 - (embedding <=> cast(:v as vector)) as score "
                "from kb_documents where deleted_at is null and embedding is not null "
                "order by embedding <=> cast(:v as vector) limit :n"
            ),
            {"v": literal, "n": limit},
        ).all()
        return {"mode": "vector", "items": [{"id": str(r[0]), "title": r[1], "category": r[2], "score": float(r[3])} for r in rows]}
    like = f"%{q}%"
    rows = session.scalars(
        select(KbDocument)
        .where(KbDocument.deleted_at.is_(None), (KbDocument.title.ilike(like) | KbDocument.content.ilike(like)))
        .limit(limit)
    ).all()
    return {
        "mode": "keyword",
        "items": [{"id": str(d.id), "title": d.title, "category": d.category, "score": 1.0} for d in rows],
    }


@app.post("/api/v1/miniapp/session")
def miniapp_session(body: dict, session: Session = Depends(get_session)):
    code = (body or {}).get("code") or ""
    if len(code) < 4:
        raise HTTPException(status_code=400, detail="invalid_code")
    openid = derive_openid(code)
    member = session.scalar(select(Member).where(Member.member_no == "M-0001", Member.deleted_at.is_(None)))
    row = session.scalar(select(MiniappSession).where(MiniappSession.openid == openid))
    if row is None:
        row = MiniappSession(
            openid=openid,
            member_id=member.id if member else None,
            scene="member_card",
            expires_at=datetime.now(timezone.utc) + timedelta(hours=12),
            org_id=member.org_id if member else uuid.uuid4(),
            site_id=member.site_id if member else uuid.uuid4(),
        )
        session.add(row)
        session.commit()
    return {"openid": openid, "scenario": "member_card", "expires_at": row.expires_at.isoformat()}


@app.get("/api/v1/internal/fixtures")
def fixtures(x_internal_probe: str | None = Header(default=None), session: Session = Depends(get_session)):
    if not probe_ok(x_internal_probe):
        raise HTTPException(status_code=403, detail="probe_required")
    member = session.scalar(select(Member).where(Member.member_no == "M-0001"))
    event = session.scalar(select(Event).where(Event.title == "产业资源对接会第 7 期"))
    opp = session.scalar(select(Opportunity).where(Opportunity.title == "会员企业采购对接 OP-0003"))
    return {
        "member_id": str(member.id) if member else None,
        "event_id": str(event.id) if event else None,
        "opportunity_id": str(opp.id) if opp else None,
        "tag": settings.build_tag,
        "role": settings.role,
    }


@app.post("/api/v1/internal/probe-write", status_code=201)
def probe_write(x_internal_probe: str | None = Header(default=None), session: Session = Depends(get_session)):
    """部署自检用探针写：只写一条审计事件，验证写入链路与数据库事务可用。"""
    if not probe_ok(x_internal_probe):
        raise HTTPException(status_code=403, detail="probe_required")
    row = AuditLog(actor="deploy.probe", action="postdeploy_probe_write", payload={"kind": "deploy_selfcheck"})
    session.add(row)
    session.commit()
    return {"ok": True, "audit_id": str(row.id), "tag": settings.build_tag}


@app.get("/api/v1/internal/stats")
def stats(x_internal_probe: str | None = Header(default=None), session: Session = Depends(get_session)):
    if not probe_ok(x_internal_probe):
        raise HTTPException(status_code=403, detail="probe_required")
    counts = {}
    for model in (Member, Event, Registration, Opportunity, KbDocument, MiniappSession):
        counts[model.__tablename__] = session.scalar(
            select(func.count()).select_from(model).where(model.deleted_at.is_(None))
        )
    return {"tag": settings.build_tag, "role": settings.role, "counts": counts}
