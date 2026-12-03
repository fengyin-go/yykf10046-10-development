"""人工复核领域服务：复核确认后最终类别回写关联预测，纠错触发标注更新。

确认复核属于办结动作，办理权限按预测复核授权联判定：
有效授权联的继任经办人可以办结，原经办人和其他人只能查询已有决定；
同一预测只允许存在一个有效复核结论，迟到的离线回执会在这里被拦截。
"""
from __future__ import annotations

from app.services import authority
from app.services.base import BaseModuleService
from app.store import store


class ReviewService(BaseModuleService):
    MODULE = "review"
    ENTITY = "人工复核"
    OPERATION_TERM = "确认复核"
    LIST_FIELDS = ["预测编号", "复核人员", "复核意见", "最终类别", "登记编号", "负责人", "附注"]
    REQUIRED_FIELDS = ["预测编号", "复核人员", "复核意见"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认复核": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
    # 确认复核要同时回写预测端，两个模块必须在同一事务快照内落库。
    TRANSACTION_MODULES = ("review", "prediction")

    def find_prediction(self, pred_id: str) -> dict[str, Any] | None:
        """按预测编号查找关联预测记录。"""
        return authority.find_prediction(pred_id)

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
            actor = str(operator or entry.get("复核人员", "")).strip()
            allowed, reason = authority.can_finalize(pred_id, actor)
            if not allowed:
                entry["abnormal"] = True
                return None, f"越权办结已拦截：{reason}"
            pred = self.find_prediction(pred_id)
            if pred is None:
                return None, f"未找到预测编号 {pred_id} 的关联预测"
            grant = authority.active_grant(pred_id)
            # 回写预测端：受理状态、实际接受的授权身份、当前经办责任
            pred["status"] = "已确认"
            pred["pending"] = False
            pred["办理身份"] = actor
            pred["授权联编号"] = grant.get("授权联编号", "") if grant else ""
            pred["当前经办人"] = actor
            entry["授权联编号"] = grant.get("授权联编号", "") if grant else ""
            entry["实际授权身份"] = actor
        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"
