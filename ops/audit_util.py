"""审计落库：每个运维动作都在目标库 audit_log 留痕（actor/action/payload）。"""

import json
import os
import sys
import uuid

from sqlalchemy import text

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts._common import db  # noqa: E402


def write_audit(url: str, actor: str, action: str, payload: dict) -> None:
    body = json.dumps(payload, ensure_ascii=False)
    with db(url) as conn:
        conn.execute(
            text("insert into audit_log (id, actor, action, payload) values (:id, :actor, :action, cast(:payload as jsonb))"),
            {"id": uuid.uuid4(), "actor": actor, "action": action, "payload": body},
        )
        conn.commit()
