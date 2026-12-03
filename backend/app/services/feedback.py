"""纠错反馈领域服务：确认纠错后自动创建标注样本并触发重训计数器。

纠错工作台是另一个办结入口，办理权限同样按预测复核授权联判定，
越权的确认纠错在工作台直接拦截；同一预测已有有效复核结论时不再受理办结。
"""
from __future__ import annotations

from app.services import authority
from app.services.base import BaseModuleService
from app.store import store


class FeedbackService(BaseModuleService):
    MODULE = "feedback"
    ENTITY = "纠错反馈"
    OPERATION_TERM = "确认纠错"
    LIST_FIELDS = ["预测编号", "错误说明", "正确类别", "纠正日期", "登记编号", "负责人", "附注"]
    REQUIRED_FIELDS = ["预测编号", "错误说明", "正确类别"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认纠错": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
    # 确认纠错要同时写自动标注样本，两个模块必须在同一事务快照内落库。
    TRANSACTION_MODULES = ("feedback", "annotation")

    def _run_action(
        self, entry_id: int, action: str, operator: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        if target == "已确认":
            pred_id = str(entry.get("预测编号", ""))
            actor = str(operator or entry.get("负责人", "")).strip()
            allowed, reason = authority.can_finalize(pred_id, actor)
            if not allowed:
                entry["abnormal"] = True
                return None, f"越权办结已拦截：{reason}"
            grant = authority.active_grant(pred_id)
            entry["授权联编号"] = grant.get("授权联编号", "") if grant else ""
            entry["实际授权身份"] = actor
            # 纠错确认→自动创建标注样本
            annotation_rows = store.rows("annotation")
            new_id = max((int(r.get("id", 0)) for r in annotation_rows), default=0) + 1
            annotation_rows.append({
                "id": new_id,
                "案例编号": pred_id,
                "标注类别": entry.get("正确类别", ""),
                "标注人员": "纠错自动标注",
                "标注日期": entry.get("纠正日期", ""),
                "status": "已确认",
                "pending": False, "abnormal": False,
            })
        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"
