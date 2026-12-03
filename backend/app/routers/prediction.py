"""预测详情专用接口：从预测页核对授权联、纠错材料并发起复核。

通用资源路由只提供列表/登记/动作，预测页还需要把授权联、复核与纠错材料
聚合到同一视图，受理回包丢失后仍能凭授权联还原原决定和当前经办责任。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from app.schemas import ActionResult, EntryPayload
from app.services import authority, service_for
from app.store import store

router = APIRouter(prefix="/api/prediction", tags=["预测复核授权"])


def _require_prediction(pred_id: str) -> dict[str, Any]:
    pred = authority.find_prediction(pred_id)
    if pred is None:
        raise HTTPException(status_code=404, detail=f"预测编号 {pred_id} 不存在")
    return pred


@router.get("/{pred_id}/authorization")
def prediction_authorization(pred_id: str) -> dict[str, Any]:
    """授权联视图：原决定、授权身份、当前可办动作与继任责任一次核对清楚。"""
    pred = _require_prediction(pred_id)
    grant = authority.active_grant(pred_id)
    review = authority.effective_review(pred_id)
    handler = authority.current_handler(pred_id)
    return {
        "预测编号": pred_id,
        "原决定": {
            "预测类别": pred.get("预测类别", ""),
            "置信度": pred.get("置信度", ""),
            "模型版本": pred.get("模型版本", ""),
            "预测状态": pred.get("status", ""),
            "原始负责人": pred.get("负责人", ""),
        },
        "有效授权联": grant,
        "当前经办人": handler,
        "有效复核结论": review,
        "可办动作": {
            "可办结": True,
            "办结身份": handler,
            "说明": "持当前经办人身份可执行确认复核/确认纠错，其他人员仅可查询已有决定",
        }
        if review is None
        else {"可办结": False, "办结身份": "", "说明": "已有有效复核结论，案件只接受查询"},
        "历史授权联": authority.grants_for(pred_id),
    }


@router.get("/{pred_id}/correction-materials")
def correction_materials(pred_id: str) -> dict[str, Any]:
    """纠错材料视图：每条材料都能追到实际接受它的授权身份。"""
    _require_prediction(pred_id)
    reviews = [
        row for row in store.rows("review") if str(row.get("预测编号", "")) == pred_id
    ]
    feedbacks = [
        row for row in store.rows("feedback") if str(row.get("预测编号", "")) == pred_id
    ]
    offline = [
        row for row in store.rows("offline_action") if str(row.get("预测编号", "")) == pred_id
    ]

    def trace(row: dict[str, Any]) -> dict[str, Any]:
        grant_no = row.get("授权联编号", "")
        grant = next(
            (g for g in authority.grants_for(pred_id) if g.get("授权联编号") == grant_no),
            None,
        )
        return {
            "材料": row,
            "授权联编号": grant_no,
            "实际授权身份": row.get("实际授权身份", ""),
            "授权联": grant,
        }

    return {
        "预测编号": pred_id,
        "当前经办人": authority.current_handler(pred_id),
        "复核材料": [trace(row) for row in reviews],
        "纠错材料": [trace(row) for row in feedbacks],
        "离线动作": [trace(row) for row in offline],
    }


@router.post("/{pred_id}/review", response_model=ActionResult)
def create_review_from_prediction(pred_id: str, payload: EntryPayload) -> ActionResult:
    """从预测详情发起人工复核：自动带上预测编号，登记为草稿进入复核工作台。"""
    _require_prediction(pred_id)
    if authority.effective_review(pred_id) is not None:
        return ActionResult(ok=False, message="该预测已有有效复核结论，不能重复发起复核")
    values = dict(payload.values)
    values["预测编号"] = pred_id
    service = service_for("review")
    entry, missing = service.create_entry(values)
    if missing:
        return ActionResult(ok=False, message=f"缺少必填字段：{'、'.join(missing)}")
    return ActionResult(ok=True, message="已从预测详情发起人工复核", entry=entry)
