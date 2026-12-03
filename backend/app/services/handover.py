"""复核交接领域服务：主管安排换岗后，把单笔预测的后续办理转给继任经办人。

交接单生效时在同一事务内完成三件事：
1. 关闭该预测此前仍有效的授权联（授权随交接而更替）；
2. 签发一张新的预测复核授权联，授权范围只覆盖交接单指向的那次预测；
3. 回写预测记录的当前经办人，预测端立刻按新责任判定可办动作。

同案例的其他轮次预测没有出现在交接单上，授权联不覆盖，保持原经办人。
"""
from __future__ import annotations

from datetime import date

from app.services import authority
from app.services.base import BaseModuleService
from app.store import store


class HandoverService(BaseModuleService):
    MODULE = "handover"
    ENTITY = "复核交接单"
    OPERATION_TERM = "生效交接"
    LIST_FIELDS = [
        "交接单编号", "预测编号", "案例编号", "原经办人", "继任经办人",
        "交接原因", "授权联编号", "登记编号", "负责人", "附注",
    ]
    REQUIRED_FIELDS = ["预测编号", "原经办人", "继任经办人", "交接原因"]
    STATUS_ORDER = ["草稿", "待生效", "已交接", "已作废"]
    ACTION_RULES = {"提交确认": "待生效", "生效交接": "已交接", "作废交接": "已作废"}
    NEGATIVE_ACTIONS = ["作废交接"]
    # 交接生效要同时写授权联并回写预测端，三张表在同一事务快照内落库。
    TRANSACTION_MODULES = ("handover", "authorization", "prediction")

    def _run_action(
        self, entry_id: int, action: str, operator: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        if target == "已交接":
            return self._activate(entry, action, target)
        entry["status"] = target
        entry["pending"] = target not in ("已交接", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"

    def _activate(
        self, entry: dict[str, Any], action: str, target: str
    ) -> tuple[dict[str, Any] | None, str]:
        pred_id = str(entry.get("预测编号", ""))
        pred = authority.find_prediction(pred_id)
        if pred is None:
            return None, f"交接失败：未找到预测编号 {pred_id} 的关联预测"
        if authority.effective_review(pred_id) is not None:
            return None, "交接失败：该预测已有有效复核结论，责任不再转移"
        if str(entry.get("原经办人", "")) == str(entry.get("继任经办人", "")):
            return None, "交接失败：继任经办人不能与原经办人相同"
        # 同一预测允许再次换岗：生效时关闭当前授权联并签发新联，
        # 历史授权联保留在授权联清单里，受理回包丢失时仍可追溯整条交接链。

        # 关闭旧授权联，再签发只覆盖本次预测的新授权联
        for grant in authority.grants_for(pred_id):
            if grant.get("status") == authority.EFFECTIVE_GRANT_STATUS:
                grant["status"] = "已关闭"
                grant["pending"] = False
                grant["关闭原因"] = f"交接单 {entry.get('交接单编号')} 生效，授权移交"
        auth_rows = store.rows("authorization")
        grant_id = max((int(row.get("id", 0)) for row in auth_rows), default=0) + 1
        grant_no = f"AUTH-{grant_id:04d}"
        auth_rows.append({
            "id": grant_id,
            "status": authority.EFFECTIVE_GRANT_STATUS,
            "pending": True,
            "abnormal": False,
            "授权联编号": grant_no,
            "交接单编号": entry.get("交接单编号", ""),
            "预测编号": pred_id,
            "案例编号": entry.get("案例编号", pred.get("案例编号", "")),
            "原经办人": entry.get("原经办人", ""),
            "继任经办人": entry.get("继任经办人", ""),
            "授权范围": f"仅限预测 {pred_id} 的复核与纠错办结",
            "交接时原决定": f"预测状态 {pred.get('status', '')}；"
                          f"预测类别 {pred.get('预测类别', '')}；"
                          f"置信度 {pred.get('置信度', '')}",
            "签发日期": date.today().isoformat(),
            "登记编号": grant_no,
            "负责人": entry.get("继任经办人", ""),
            "附注": "授权只覆盖交接单指向的那次预测",
        })

        # 回写预测端的当前经办责任，原决定字段保持不变
        pred["当前经办人"] = entry.get("继任经办人", "")
        pred["授权联编号"] = grant_no
        entry["授权联编号"] = grant_no
        entry["status"] = target
        entry["pending"] = target not in ("已交接", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"交接已生效：授权联 {grant_no} 签发，{pred_id} 后续办理转给继任经办人"
