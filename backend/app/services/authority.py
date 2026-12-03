"""预测复核授权联的共享判定逻辑。

授权联由交接单生效时签发，只覆盖交接单指向的那一次预测（按预测编号精确匹配，
同案例的其他轮次不被授权）。预测端与纠错端办理前都在这里核验：

- 没有有效授权联 → 仅预测记录上的负责人可办结；
- 存在有效授权联 → 只有授权联的继任经办人可办结，原经办人只能查询已有决定；
- 同一预测一旦存在有效复核结论，后续办结请求一律拦截，保证并发下只有一个结论。
"""
from __future__ import annotations

from typing import Any

from app.store import store

EFFECTIVE_GRANT_STATUS = "有效授权"
TERMINAL_REVIEW_STATUS = "已确认"


def find_prediction(pred_id: str) -> dict[str, Any] | None:
    return next(
        (row for row in store.rows("prediction") if str(row.get("案例编号", "")) == str(pred_id)),
        None,
    )


def grants_for(pred_id: str) -> list[dict[str, Any]]:
    pred_id = str(pred_id)
    return [
        row
        for row in store.rows("authorization")
        if str(row.get("预测编号", "")) == pred_id
    ]


def active_grant(pred_id: str) -> dict[str, Any] | None:
    """返回该预测当前仍然有效的授权联；已关闭的授权联不再授予任何权限。"""
    return next(
        (row for row in grants_for(pred_id) if row.get("status") == EFFECTIVE_GRANT_STATUS),
        None,
    )


def effective_review(pred_id: str) -> dict[str, Any] | None:
    """该预测已生效的复核结论；存在即意味着案件已有唯一有效结论。"""
    pred_id = str(pred_id)
    return next(
        (
            row
            for row in store.rows("review")
            if str(row.get("预测编号", "")) == pred_id
            and row.get("status") == TERMINAL_REVIEW_STATUS
        ),
        None,
    )


def current_handler(pred_id: str) -> str:
    """凭授权联判定当前经办责任：有有效授权联看继任经办人，否则看预测负责人。"""
    grant = active_grant(pred_id)
    if grant:
        return str(grant.get("继任经办人", ""))
    pred = find_prediction(pred_id)
    return str(pred.get("负责人", "")) if pred else ""


def can_finalize(pred_id: str, operator: str) -> tuple[bool, str]:
    """判断经办人能否对该预测执行办结动作（确认复核 / 确认纠错）。"""
    operator = str(operator or "").strip()
    if not operator:
        return False, "缺少办理人身份，无法核验授权联"
    pred = find_prediction(pred_id)
    if pred is None:
        return False, f"未找到预测编号 {pred_id} 的关联预测"
    if effective_review(pred_id) is not None:
        return False, "该预测已存在有效复核结论，案件只能保留一个结论"
    grant = active_grant(pred_id)
    if grant is None:
        if str(pred.get("负责人", "")) == operator:
            return True, "负责人持有原决定办理权"
        return False, f"{operator} 不是该预测的负责人，且没有有效授权联，仅可查询已有决定"
    if str(grant.get("继任经办人", "")) == operator:
        return True, f"授权联 {grant.get('授权联编号')} 授予该预测的继任办理权"
    return False, (
        f"授权联 {grant.get('授权联编号')} 已把该预测转给"
        f"{grant.get('继任经办人')}，{operator} 只能查询已有决定"
    )
