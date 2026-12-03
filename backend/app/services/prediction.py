"""预测结果领域服务：低置信度自动标记需要人工复核，关联模型版本和分类树。

确认预测同样属于办结动作，办理权限按预测复核授权联判定：
有效授权联的继任经办人可办结，原经办人交接后只能查询已有决定。
"""
from __future__ import annotations

from app.services import authority
from app.services.base import BaseModuleService
from app.store import store


class PredictionService(BaseModuleService):
    MODULE = "prediction"
    ENTITY = "预测结果"
    OPERATION_TERM = "确认预测"
    LIST_FIELDS = ["案例编号", "预测类别", "置信度", "模型版本", "登记编号", "负责人", "附注"]
    REQUIRED_FIELDS = ["案例编号", "预测类别", "置信度"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认预测": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
    # 办结核验要读取授权联与复核结论，全部放进同一事务快照保证判定一致。
    TRANSACTION_MODULES = ("prediction", "authorization", "review")

    def _check_confidence_threshold(self, confidence: float) -> bool:
        """检查置信度是否低于阈值，低于阈值需要人工复核。"""
        rules = store.rows("confidence")
        for rule in rules:
            if rule.get("status") != "已确认":
                continue
            try:
                threshold = float(rule.get("最低阈值", 50))
            except (TypeError, ValueError):
                continue
            if confidence < threshold:
                return True
        return False

    def _run_action(self, entry_id: int, action: str, operator: str | None = None):
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        if target == "已确认":
            pred_id = str(entry.get("案例编号", ""))
            actor = str(operator or entry.get("负责人", "")).strip()
            allowed, reason = authority.can_finalize(pred_id, actor)
            if not allowed:
                entry["abnormal"] = True
                return None, f"越权办结已拦截：{reason}"
            grant = authority.active_grant(pred_id)
            conf = float(entry.get("置信度", 100))
            if self._check_confidence_threshold(conf):
                entry["abnormal"] = True
            # 记录实际接受的授权身份，受理回包丢失后仍可凭授权联追溯
            entry["办理身份"] = actor
            entry["授权联编号"] = grant.get("授权联编号", "") if grant else ""
            entry["当前经办人"] = actor
        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        return entry, f"{self.ENTITY}已{action}"
