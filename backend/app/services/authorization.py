"""预测复核授权联领域服务：交接单生效时签发，是两端判定办理权限的唯一凭据。

授权联按预测编号精确授权，只覆盖交接单指向的那次预测；
关闭后不再授予任何办理权，原经办人与其他人员均只能查询已有决定。
受理回包丢失时，凭授权联仍可还原原决定与当前经办责任。
"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.store import store


class AuthorizationService(BaseModuleService):
    MODULE = "authorization"
    ENTITY = "预测复核授权联"
    OPERATION_TERM = "关闭授权"
    LIST_FIELDS = [
        "授权联编号", "交接单编号", "预测编号", "案例编号", "原经办人",
        "继任经办人", "授权范围", "交接时原决定", "签发日期", "登记编号", "负责人", "附注",
    ]
    REQUIRED_FIELDS = ["预测编号", "原经办人", "继任经办人", "授权范围"]
    STATUS_ORDER = ["有效授权", "已关闭"]
    ACTION_RULES = {"关闭授权": "已关闭"}
    NEGATIVE_ACTIONS: list[str] = []

    def _run_action(self, entry_id, action, operator=None):
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        entry["status"] = target
        entry["pending"] = target == "有效授权"
        return entry, f"{self.ENTITY}已{action}"
