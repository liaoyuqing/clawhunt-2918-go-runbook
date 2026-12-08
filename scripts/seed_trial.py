"""生成试运行环境的确定性虚构数据：base 组在初始全量内，delta 组在增量迁移窗口内。"""

import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts._common import db, env, mask_url, write_json  # noqa: E402

BASE_TS = datetime(2026, 12, 1, 9, 0, 0, tzinfo=timezone(timedelta(hours=8)))
DELTA_TS = datetime(2026, 12, 8, 3, 5, 0, tzinfo=timezone(timedelta(hours=8)))
WATERMARK = "2026-12-08T03:00:00+08:00"
ORG = uuid.uuid5(uuid.NAMESPACE_URL, "org/member-space-demo")
SITE = uuid.uuid5(uuid.NAMESPACE_URL, "site/member-space-demo/hq")
NS = uuid.NAMESPACE_URL


def uid(kind: str, n: int) -> uuid.UUID:
    return uuid.uuid5(NS, f"claw2918/{kind}/{n}")


def main() -> int:
    url = env("CLAW_TRIAL_DB_URL")
    password = env("CLAW_SEED_PASSWORD")
    salt = "demo-salt"
    import hashlib

    pwd_hash = hashlib.sha256(f"{salt}:{password}".encode()).hexdigest()

    counts: dict[str, int] = {}
    with db(url) as conn:
        conn.execute(
            text(
                "truncate table audit_log, miniapp_sessions, kb_documents, opportunities, "
                "registrations, events, members, users cascade"
            )
        )

        users = [("smoke.qa", "测试负责人 QA"), ("release.mgr", "发布经理"), ("dba.ops", "数据库管理员"),
                 ("sre.ops", "值班运维"), ("biz.rep", "业务验收代表"), ("cm.lead", "变更经理")]
        for index, (login, display) in enumerate(users, start=1):
            conn.execute(
                text(
                    "insert into users (id, org_id, site_id, created_at, created_by, updated_at, login_name, "
                    "password_hash, salt, display_name, role, is_active) values (:id, :org, :site, :ts, 'seed', :ts, "
                    ":login, :hash, :salt, :display, 'staff', true)"
                ),
                {"id": uid("user", index), "org": ORG, "site": SITE, "ts": BASE_TS, "login": login,
                 "hash": pwd_hash, "salt": salt, "display": display},
            )

        for n in range(1, 61):
            deleted = BASE_TS + timedelta(days=1) if n % 20 == 0 else None
            conn.execute(
                text(
                    "insert into members (id, org_id, site_id, created_at, created_by, updated_at, deleted_at, "
                    "member_no, name, phone_masked, company, tier, status) values (:id, :org, :site, :ts, 'seed', :ts, "
                    ":deleted, :no, :name, :phone, :company, :tier, 'active')"
                ),
                {"id": uid("member", n), "org": ORG, "site": SITE, "ts": BASE_TS, "deleted": deleted,
                 "no": f"M-{n:04d}", "name": f"会员联系人 {n:03d}", "phone": f"138****{n:04d}"[:11] if n < 1000 else "138****0000",
                 "company": f"示例会员企业 {n:03d}", "tier": "gold" if n % 5 == 0 else "basic"},
            )

        for n in range(1, 9):
            title = "产业资源对接会第 7 期" if n == 7 else f"产业资源对接会第 {n} 期"
            conn.execute(
                text(
                    "insert into events (id, org_id, site_id, created_at, created_by, updated_at, title, starts_at, "
                    "capacity, fee_cents, status) values (:id, :org, :site, :ts, 'seed', :ts, :title, :starts, 50, "
                    ":fee, 'open')"
                ),
                {"id": uid("event", n), "org": ORG, "site": SITE, "ts": BASE_TS, "title": title,
                 "starts": BASE_TS + timedelta(days=20 + n), "fee": 19900 if n == 7 else 9900},
            )

        for n in range(1, 41):
            deleted = BASE_TS + timedelta(hours=2) if n in (7, 23) else None
            conn.execute(
                text(
                    "insert into registrations (id, org_id, site_id, created_at, created_by, updated_at, deleted_at, "
                    "event_id, member_id, seat_count, fee_cents, status) values (:id, :org, :site, :ts, 'seed', :ts, "
                    ":deleted, :event, :member, :seats, :fee, 'confirmed')"
                ),
                {"id": uid("registration", n), "org": ORG, "site": SITE, "ts": BASE_TS, "deleted": deleted,
                 "event": uid("event", (n % 8) + 1), "member": uid("member", n), "seats": (n % 3) + 1,
                 "fee": ((n % 3) + 1) * 9900},
            )

        for n in range(1, 26):
            title = "会员企业采购对接 OP-0003" if n == 3 else f"会员企业资源对接 OP-{n:04d}"
            conn.execute(
                text(
                    "insert into opportunities (id, org_id, site_id, created_at, created_by, updated_at, member_id, "
                    "title, stage, amount_cents, owner_name) values (:id, :org, :site, :ts, 'seed', :ts, :member, "
                    ":title, 'lead', :amount, :owner)"
                ),
                {"id": uid("opportunity", n), "org": ORG, "site": SITE, "ts": BASE_TS, "member": uid("member", n),
                 "title": title, "amount": 1280000 if n == 3 else 250000 + n * 10000, "owner": f"招商顾问 {n:02d}"},
            )

        for n in range(1, 31):
            embedding = f"[{(n % 7) / 7:.4f},{(n % 5) / 5:.4f},{(n % 3) / 3:.4f}]"
            conn.execute(
                text(
                    "insert into kb_documents (id, org_id, site_id, created_at, created_by, updated_at, title, content, "
                    "category, embedding) values (:id, :org, :site, :ts, 'seed', :ts, :title, :content, :category, "
                    "cast(:embedding as vector))"
                ),
                {"id": uid("kb", n), "org": ORG, "site": SITE, "ts": BASE_TS,
                 "title": f"会员档案维护 SOP 第 {n} 节" if n <= 10 else f"资源对接流程说明 {n}",
                 "content": "会员档案字段规范、变更留痕与软删除要求；活动报名与商机流转的审批口径。" if n % 2 == 0 else "招商工作台操作指引与知识库检索示例。",
                 "category": "sop" if n <= 10 else "guide", "embedding": embedding},
            )

        for n in range(1, 13):
            conn.execute(
                text(
                    "insert into miniapp_sessions (id, org_id, site_id, created_at, created_by, updated_at, openid, "
                    "member_id, scene, expires_at) values (:id, :org, :site, :ts, 'seed', :ts, :openid, :member, "
                    "'member_card', :expires)"
                ),
                {"id": uid("miniapp", n), "org": ORG, "site": SITE, "ts": BASE_TS,
                 "openid": f"oi_base_{n:04d}", "member": uid("member", n), "expires": BASE_TS + timedelta(days=30)},
            )

        # 增量窗口内的变更：更新既有行 + 新增行（模拟切换前 24 小时的业务写入）
        for n in (41, 47, 53):
            conn.execute(
                text("update members set status = 'pending_review', updated_at = :ts where id = :id"),
                {"ts": DELTA_TS, "id": uid("member", n)},
            )
        for n in (41, 42, 43, 44, 45, 46):
            conn.execute(
                text(
                    "insert into registrations (id, org_id, site_id, created_at, created_by, updated_at, event_id, "
                    "member_id, seat_count, fee_cents, status) values (:id, :org, :site, :ts, 'trial-app', :ts, :event, "
                    ":member, 1, 19900, 'confirmed')"
                ),
                {"id": uid("registration", n), "org": ORG, "site": SITE, "ts": DELTA_TS,
                 "event": uid("event", 7), "member": uid("member", n)},
            )
        for n in (26, 27, 28, 29, 30):
            conn.execute(
                text(
                    "insert into opportunities (id, org_id, site_id, created_at, created_by, updated_at, member_id, "
                    "title, stage, amount_cents, owner_name) values (:id, :org, :site, :ts, 'trial-app', :ts, :member, "
                    ":title, 'qualified', :amount, :owner)"
                ),
                {"id": uid("opportunity", n), "org": ORG, "site": SITE, "ts": DELTA_TS, "member": uid("member", n),
                 "title": f"会员企业资源对接 OP-{n:04d}", "amount": 300000 + n * 10000, "owner": f"招商顾问 {n:02d}"},
            )
        for n in (31, 32, 33):
            conn.execute(
                text(
                    "insert into kb_documents (id, org_id, site_id, created_at, created_by, updated_at, title, content, "
                    "category) values (:id, :org, :site, :ts, 'trial-app', :ts, :title, :content, 'sop')"
                ),
                {"id": uid("kb", n), "org": ORG, "site": SITE, "ts": DELTA_TS,
                 "title": f"会员档案维护 SOP 第 {n} 节", "content": "会员等级变更需双人复核，金额字段以分存储。"},
            )
        for n in (13, 14):
            conn.execute(
                text(
                    "insert into miniapp_sessions (id, org_id, site_id, created_at, created_by, updated_at, openid, "
                    "member_id, scene, expires_at) values (:id, :org, :site, :ts, 'trial-app', :ts, :openid, :member, "
                    "'member_card', :expires)"
                ),
                {"id": uid("miniapp", n), "org": ORG, "site": SITE, "ts": DELTA_TS, "openid": f"oi_delta_{n:04d}",
                 "member": uid("member", n), "expires": DELTA_TS + timedelta(days=30)},
            )
        conn.commit()

        for table in ("members", "events", "registrations", "opportunities", "kb_documents", "miniapp_sessions"):
            counts[table] = conn.execute(text(f"select count(*) from {table}")).scalar()

    payload = {
        "database": mask_url(url),
        "base_ts": BASE_TS.isoformat(),
        "delta_ts": DELTA_TS.isoformat(),
        "watermark": WATERMARK,
        "counts": counts,
    }
    write_json("evidence/seed-summary.json", payload)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
