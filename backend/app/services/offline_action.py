"""离线动作登记领域服务：纠错工作台离线时先登记已领动作，复联后核验权限归属。

每条离线登记复联核验后只可能有三种结果：
- 获准确认：登记人持有效授权联（或为无授权联时的负责人），且预测尚无有效结论，
  离线办结被接受，复核结论/纠错结论正式落库；
- 越权退回：登记人没有该预测的办理权（典型场景：甲交接后离线办结回执迟到），
  动作退回并标异常，不产生有效结论；
- 已转办：授权联显示该预测已转给继任经办人，登记动作随责任移交，由继任者继续办理。

核验在跨模块事务内进行，与在线办结共用同一套授权联判定，
因此甲、乙并发办理时案件最终仍只有一个有效复核结论。
"""
from __future__ import annotations

from typing import Any

from app.services import authority
from app.services.base import BaseModuleService
from app.store import store

RESULT_APPROVED = "获准确认"
RESULT_REJECTED = "越权退回"
RESULT_TRANSFERRED = "已转办"


class OfflineActionService(BaseModuleService):
    MODULE = "offline_action"
    ENTITY = "离线动作登记"
    OPERATION_TERM = "复联核验"
    LIST_FIELDS = [
        "离线编号", "预测编号", "登记人员", "动作类型", "登记时间",
        "授权联编号", "核验结果", "核验说明", "登记编号", "负责人", "附注",
    ]
    REQUIRED_FIELDS = ["预测编号", "登记人员", "动作类型", "登记时间"]
    STATUS_ORDER = ["待核验", RESULT_APPROVED, RESULT_REJECTED, RESULT_TRANSFERRED]
    ACTION_RULES = {"复联核验": RESULT_APPROVED}
    NEGATIVE_ACTIONS: list[str] = []
    # 核验可能落复核/纠错/标注结论并回写预测端，全部在同一事务快照内完成。
    TRANSACTION_MODULES = (
        "offline_action", "authorization", "prediction",
        "review", "feedback", "annotation",
    )

    def _run_action(self, entry_id, action, operator=None):
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action != "复联核验":
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        return self._reconcile(entry)

    def _reconcile(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        if entry.get("status") != "待核验":
            return None, f"离线登记 {entry.get('离线编号')} 已核验，结果为 {entry.get('status')}，不能重复核验"
        pred_id = str(entry.get("预测编号", ""))
        actor = str(entry.get("登记人员", "")).strip()
        grant = authority.active_grant(pred_id)
        entry["授权联编号"] = grant.get("授权联编号", "") if grant else ""

        pred = authority.find_prediction(pred_id)
        if pred is None:
            return self._finish(entry, RESULT_REJECTED, f"预测 {pred_id} 不存在，离线动作退回", abnormal=True)

        # 已存在有效结论：迟到回执一律退回，保证只有一个有效复核结论
        if authority.effective_review(pred_id) is not None:
            return self._finish(
                entry, RESULT_REJECTED,
                "该预测已有有效复核结论，迟到的离线办结回执退回，不产生第二个结论",
                abnormal=True,
            )

        allowed, reason = authority.can_finalize(pred_id, actor)
        if not allowed:
            # 授权联指向继任者：区分“已转办”与普通“越权退回”
            if grant is not None and str(grant.get("继任经办人", "")) != actor:
                return self._finish(
                    entry, RESULT_TRANSFERRED,
                    f"授权联 {grant.get('授权联编号')} 显示该预测已转给"
                    f"{grant.get('继任经办人')}，离线动作随责任移交",
                )
            return self._finish(entry, RESULT_REJECTED, f"越权办结已拦截：{reason}", abnormal=True)

        return self._materialize(entry, grant, reason)

    def _materialize(
        self, entry: dict[str, Any], grant: dict[str, Any] | None, reason: str
    ) -> tuple[dict[str, Any] | None, str]:
        """获准确认：把离线期间登记的办结动作正式落到对应业务模块。"""
        pred_id = str(entry.get("预测编号", ""))
        actor = str(entry.get("登记人员", "")).strip()
        kind = str(entry.get("动作类型", ""))
        grant_no = grant.get("授权联编号", "") if grant else ""

        if kind == "确认纠错":
            feedback_rows = store.rows("feedback")
            new_id = max((int(row.get("id", 0)) for row in feedback_rows), default=0) + 1
            feedback_rows.append({
                "id": new_id,
                "status": "已确认",
                "pending": False,
                "abnormal": False,
                "预测编号": pred_id,
                "错误说明": entry.get("附注", "离线登记纠错"),
                "正确类别": entry.get("正确类别", ""),
                "纠正日期": entry.get("登记时间", ""),
                "授权联编号": grant_no,
                "实际授权身份": actor,
                "登记编号": f"OFF-FB-{new_id:04d}",
                "负责人": actor,
                "附注": "离线动作复联核验后获准确认",
            })
            annotation_rows = store.rows("annotation")
            anno_id = max((int(row.get("id", 0)) for row in annotation_rows), default=0) + 1
            annotation_rows.append({
                "id": anno_id,
                "案例编号": pred_id,
                "标注类别": entry.get("正确类别", ""),
                "标注人员": "纠错自动标注",
                "标注日期": entry.get("登记时间", ""),
                "status": "已确认",
                "pending": False, "abnormal": False,
            })
        else:
            # 默认按确认复核落库，形成该预测唯一的有效复核结论
            review_rows = store.rows("review")
            new_id = max((int(row.get("id", 0)) for row in review_rows), default=0) + 1
            review_rows.append({
                "id": new_id,
                "status": "已确认",
                "pending": False,
                "abnormal": False,
                "预测编号": pred_id,
                "复核人员": actor,
                "复核意见": entry.get("附注", "离线登记复核，复联后获准确认"),
                "最终类别": entry.get("最终类别", ""),
                "授权联编号": grant_no,
                "实际授权身份": actor,
                "登记编号": f"OFF-RV-{new_id:04d}",
                "负责人": actor,
                "附注": "离线动作复联核验后获准确认",
            })

        pred = authority.find_prediction(pred_id)
        if pred is not None:
            pred["status"] = "已确认"
            pred["pending"] = False
            pred["办理身份"] = actor
            pred["授权联编号"] = grant_no
            pred["当前经办人"] = actor
        return self._finish(entry, RESULT_APPROVED, f"权限核验通过（{reason}），离线办结已确认落库")

    def _finish(
        self, entry: dict[str, Any], result: str, note: str, *, abnormal: bool = False
    ) -> tuple[dict[str, Any], str]:
        entry["status"] = result
        entry["核验结果"] = result
        entry["核验说明"] = note
        entry["pending"] = False
        entry["abnormal"] = abnormal
        return entry, note
