"""交接/授权联/离线核验全链路场景测试。

运行：cd backend && WORKBENCH_DB=/tmp/wb-handover-test.sqlite3 \
      .venv/bin/python tests/test_handover_scenario.py
"""
from __future__ import annotations

import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="wb-handover-")
os.environ["WORKBENCH_DB"] = os.path.join(_tmp, "test.sqlite3")

from fastapi import HTTPException  # noqa: E402

from app.routers import prediction as prediction_router  # noqa: E402
from app.schemas import EntryPayload  # noqa: E402
from app.services import authority, service_for  # noqa: E402
from app.store import store  # noqa: E402

PASS = []


def check(name: str, condition: bool, detail: str = "") -> None:
    if not condition:
        raise AssertionError(f"{name} 失败：{detail}")
    PASS.append(name)
    print(f"  ✓ {name}")


def make_prediction(code: str, owner: str, category: str = "物流") -> str:
    service = service_for("prediction")
    entry, missing = service.create_entry({
        "案例编号": code, "预测类别": category, "置信度": "42",
        "模型版本": "MODE-0003", "负责人": owner,
    })
    assert not missing, missing
    return code


def make_review(pred_id: str, person: str) -> int:
    service = service_for("review")
    entry, missing = service.create_entry({
        "预测编号": pred_id, "复核人员": person,
        "复核意见": f"{person} 的复核意见", "最终类别": "物流",
    })
    assert not missing, missing
    return int(entry["id"])


def make_feedback(pred_id: str, person: str) -> int:
    service = service_for("feedback")
    entry, missing = service.create_entry({
        "预测编号": pred_id, "错误说明": "归因错误", "正确类别": "物流",
        "纠正日期": "2026-12-02", "负责人": person,
    })
    assert not missing, missing
    return int(entry["id"])


def make_handover(pred_id: str, old: str, new: str) -> dict:
    service = service_for("handover")
    entry, missing = service.create_entry({
        "交接单编号": f"HAND-{pred_id}", "预测编号": pred_id,
        "案例编号": pred_id, "原经办人": old, "继任经办人": new,
        "交接原因": "主管安排换岗",
    })
    assert not missing, missing
    return entry


def make_offline(pred_id: str, person: str, kind: str = "确认复核", **extra) -> int:
    service = service_for("offline_action")
    values = {
        "离线编号": f"OFFL-{pred_id}-{person}", "预测编号": pred_id,
        "登记人员": person, "动作类型": kind, "登记时间": "2026-12-02",
    }
    values.update(extra)
    entry, missing = service.create_entry(values)
    assert not missing, missing
    return int(entry["id"])


print("== 场景一：种子数据里的物流换岗主线（甲离线回执迟到） ==")
# R1 已有有效授权联 AUTH-0001：继任乙；甲只能查询
ok, _ = authority.can_finalize("PRED-LOG-R1", "甲")
check("甲对已交接的R1无办结权", ok is False)
ok, _ = authority.can_finalize("PRED-LOG-R1", "乙")
check("乙凭授权联拥有R1办结权", ok is True)
ok, _ = authority.can_finalize("PRED-LOG-R1", "丙")
check("无关人员丙无R1办结权", ok is False)
# R2 同案例不同轮，未交接，甲仍是负责人
ok, _ = authority.can_finalize("PRED-LOG-R2", "甲")
check("甲对未交接的R2仍有办结权", ok is True)
ok, _ = authority.can_finalize("PRED-LOG-R2", "乙")
check("授权联不覆盖R2，乙无R2办结权", ok is False)

review_service = service_for("review")
# 甲在复核工作台确认 → 越权拦截，记录标异常且状态不变
entry, msg = review_service.run_action(4, "确认复核", "甲")
check("甲的确认复核被越权拦截", entry is None and "越权办结已拦截" in msg, msg)
blocked = store.find("review", 4)
check("被拦截后复核单仍是草稿并标异常", blocked["status"] == "草稿" and blocked["abnormal"] is True)
# 乙确认 → 成功，预测端回写实际授权身份
entry, msg = review_service.run_action(4, "确认复核", "乙")
check("乙确认复核成功", entry is not None and entry["status"] == "已确认", msg)
pred_r1 = authority.find_prediction("PRED-LOG-R1")
check("预测端回写办理身份乙与授权联号",
      pred_r1["办理身份"] == "乙" and pred_r1["授权联编号"] == "AUTH-0001"
      and pred_r1["当前经办人"] == "乙")
# 甲迟到的离线回执复联核验 → 已有结论，越权退回
offline_service = service_for("offline_action")
entry, msg = offline_service.run_action(1, "复联核验")
check("甲迟到离线回执被越权退回",
      entry is not None and entry["status"] == "越权退回" and entry["abnormal"] is True, msg)
# R2 的离线登记（甲仍是负责人）→ 获准确认并落复核结论
entry, msg = offline_service.run_action(2, "复联核验")
check("R2离线登记获准确认", entry is not None and entry["status"] == "获准确认", msg)
r2_reviews = [r for r in store.rows("review")
              if r["预测编号"] == "PRED-LOG-R2" and r["status"] == "已确认"]
check("R2生成唯一有效复核结论", len(r2_reviews) == 1)
# 同一预测只有一个有效结论：乙再确认一次被拦截
entry, msg = review_service.run_action(4, "确认复核", "乙")
check("已有结论后重复办结被拦截", entry is None and "只能保留一个结论" in msg, msg)
# 离线登记不可重复核验
entry, msg = offline_service.run_action(1, "复联核验")
check("离线登记重复核验被拒绝", entry is None and "不能重复核验" in msg, msg)
# 交接单在已有结论后不能再生效
handover_service = service_for("handover")
entry, msg = handover_service.run_action(1, "生效交接")
check("已有结论的预测不能再交接", entry is None and "责任不再转移" in msg, msg)

print("== 场景二：从预测详情核对授权联与纠错材料 ==")
view = prediction_router.prediction_authorization("PRED-LOG-R1")
check("授权联视图还原原决定", view["原决定"]["原始负责人"] == "甲"
      and view["原决定"]["预测类别"] == "物流")
check("授权联视图指向继任乙", view["有效授权联"]["继任经办人"] == "乙"
      and view["当前经办人"] == "乙")
check("已有结论后可办动作显示仅查询", view["可办动作"]["可办结"] is False)
materials = prediction_router.correction_materials("PRED-LOG-R1")
accepted = [m for m in materials["复核材料"] if m["材料"]["status"] == "已确认"]
check("纠错材料追到实际接受的授权身份",
      accepted and accepted[0]["实际授权身份"] == "乙"
      and accepted[0]["授权联编号"] == "AUTH-0001")
check("离线动作材料可追溯授权联",
      any(m["材料"]["status"] == "越权退回" for m in materials["离线动作"]))
try:
    prediction_router.prediction_authorization("NOT-EXIST")
    raise AssertionError("不存在的预测应返回404")
except HTTPException as exc:
    check("未知预测详情返回404", exc.status_code == 404)
# 从预测详情发起复核（用尚未办理的预测）
p_open = make_prediction("T-OPEN", "甲")
result = prediction_router.create_review_from_prediction(
    p_open, EntryPayload(values={"复核人员": "甲", "复核意见": "预测页发起"}))
check("预测详情可发起复核", result.ok is True and result.entry["预测编号"] == p_open)
again = prediction_router.create_review_from_prediction(
    "PRED-LOG-R2", EntryPayload(values={"复核人员": "甲", "复核意见": "重复发起"}))
check("已有结论的预测不能重复发起复核", again.ok is False)

print("== 场景三：交接生效签发授权联，授权只覆盖单笔预测 ==")
p1, p2 = make_prediction("T-P1", "甲"), make_prediction("T-P2", "甲")
hand = make_handover(p1, "甲", "乙")
handover_service.run_action(int(hand["id"]), "提交确认")
entry, msg = handover_service.run_action(int(hand["id"]), "生效交接")
check("交接生效并签发授权联", entry is not None and entry["授权联编号"].startswith("AUTH-"), msg)
grant_no = entry["授权联编号"]
grant = authority.active_grant(p1)
check("新授权联只覆盖交接单指向的预测",
      grant is not None and grant["预测编号"] == p1
      and p1 in grant["授权范围"] and authority.active_grant(p2) is None)
check("授权联快照保留交接时原决定", "预测类别" in grant["交接时原决定"])
check("预测端当前经办人更新为乙", authority.find_prediction(p1)["当前经办人"] == "乙")
ok, _ = authority.can_finalize(p1, "甲")
check("交接后甲对P1只能查询", ok is False)
ok, _ = authority.can_finalize(p1, "乙")
check("交接后乙可办结P1", ok is True)
ok, _ = authority.can_finalize(p2, "甲")
check("另一笔P2仍归甲办理", ok is True)

print("== 场景四：再次换岗（乙→丙）关闭旧联签发新联 ==")
hand2 = make_handover(p1, "乙", "丙")
entry, msg = handover_service.run_action(int(hand2["id"]), "生效交接")
check("再次交接生效", entry is not None, msg)
old_grant = next(g for g in authority.grants_for(p1) if g["授权联编号"] == grant_no)
check("旧授权联已关闭", old_grant["status"] == "已关闭")
check("当前有效授权联指向丙", authority.active_grant(p1)["继任经办人"] == "丙")
ok, _ = authority.can_finalize(p1, "乙")
check("再交接后乙失去办结权", ok is False)
ok, _ = authority.can_finalize(p1, "丙")
check("丙取得办结权", ok is True)
# 原经办人不能与继任相同
bad = make_handover(p2, "甲", "甲")
entry, msg = handover_service.run_action(int(bad["id"]), "生效交接")
check("继任与原经办相同被拒绝", entry is None and "不能与原经办人相同" in msg, msg)

print("== 场景五：离线三态——获准确认 / 已转办 / 越权退回 ==")
# 获准确认：丙在 P1 离线登记，复联后落库
off_id = make_offline(p1, "丙", 最终类别="物流")
entry, msg = offline_service.run_action(off_id, "复联核验")
check("继任者离线动作获准确认", entry["status"] == "获准确认", msg)
check("获准确认落了有效复核结论", authority.effective_review(p1) is not None
      and authority.effective_review(p1)["实际授权身份"] == "丙")
# 已转办：交接生效后甲的离线登记随责任移交
p3 = make_prediction("T-P3", "甲")
off_id = make_offline(p3, "甲")
h3 = make_handover(p3, "甲", "乙")
handover_service.run_action(int(h3["id"]), "生效交接")
entry, msg = offline_service.run_action(off_id, "复联核验")
check("甲离线动作在交接后标记已转办", entry["status"] == "已转办" and "转给乙" in msg, msg)
check("已转办不产生结论", authority.effective_review(p3) is None)
# 越权退回：无关人员丙的离线登记
p4 = make_prediction("T-P4", "甲")
off_id = make_offline(p4, "丙")
entry, msg = offline_service.run_action(off_id, "复联核验")
check("无授权人员离线动作越权退回", entry["status"] == "越权退回" and entry["abnormal"] is True, msg)
# 离线纠错获准确认会同时建标注样本
p5 = make_prediction("T-P5", "甲")
h5 = make_handover(p5, "甲", "乙")
handover_service.run_action(int(h5["id"]), "生效交接")
off_id = make_offline(p5, "乙", kind="确认纠错", 正确类别="物流")
before = len(store.rows("annotation"))
entry, msg = offline_service.run_action(off_id, "复联核验")
check("离线纠错获准确认并生成标注", entry["status"] == "获准确认"
      and len(store.rows("annotation")) == before + 1, msg)

print("== 场景五补：预测端自身的确认预测也按授权联判定 ==")
pe = make_prediction("T-PE", "甲")
he = make_handover(pe, "甲", "乙")
handover_service.run_action(int(he["id"]), "生效交接")
pe_row = authority.find_prediction(pe)
entry, msg = service_for("prediction").run_action(int(pe_row["id"]), "确认预测", "甲")
check("预测端拦截甲的越权确认预测", entry is None and "越权办结已拦截" in msg, msg)
entry, msg = service_for("prediction").run_action(int(pe_row["id"]), "确认预测", "乙")
check("乙在预测端确认预测成功", entry is not None and entry["办理身份"] == "乙"
      and entry["授权联编号"].startswith("AUTH-"), msg)

print("== 场景六：纠错工作台在线越权拦截 ==")
p6 = make_prediction("T-P6", "甲")
h6 = make_handover(p6, "甲", "乙")
handover_service.run_action(int(h6["id"]), "生效交接")
fb_id = make_feedback(p6, "甲")
entry, msg = service_for("feedback").run_action(fb_id, "确认纠错", "甲")
check("纠错台拦截甲的越权办结", entry is None and "越权办结已拦截" in msg, msg)
entry, msg = service_for("feedback").run_action(fb_id, "确认纠错", "乙")
check("乙在纠错台办结成功", entry is not None and entry["status"] == "已确认", msg)
check("纠错结论记录实际授权身份", entry["实际授权身份"] == "乙" and entry["授权联编号"])

print("== 场景七：并发办理只保留一个有效结论 ==")
p7 = make_prediction("T-P7", "甲")
h7 = make_handover(p7, "甲", "乙")
handover_service.run_action(int(h7["id"]), "生效交接")
rv_a, rv_b = make_review(p7, "甲"), make_review(p7, "乙")
# 写事务 BEGIN IMMEDIATE 串行化：乙先办结成功
entry, msg_b = review_service.run_action(rv_b, "确认复核", "乙")
check("并发中乙的办结成功", entry is not None, msg_b)
# 甲的迟到办结（模拟离线回执晚到）被拦截
entry, msg_a = review_service.run_action(rv_a, "确认复核", "甲")
check("并发中甲的办结被拦截", entry is None and "越权办结已拦截" in msg_a, msg_a)
confirmed = [r for r in store.rows("review")
             if r["预测编号"] == p7 and r["status"] == "已确认"]
check("案件只保留一个有效复核结论", len(confirmed) == 1 and confirmed[0]["复核人员"] == "乙")

print("== 场景八：兼容性与授权联关闭 ==")
# 不传 operator 时回退到记录上的复核人员
p8 = make_prediction("T-P8", "甲")
rv = make_review(p8, "甲")
entry, msg = review_service.run_action(rv, "确认复核")
check("无operator时按复核人员字段核验", entry is not None and entry["status"] == "已确认", msg)
# 授权联手动关闭后不再授权
p9 = make_prediction("T-P9", "甲")
h9 = make_handover(p9, "甲", "乙")
entry_h, _ = handover_service.run_action(int(h9["id"]), "生效交接")
auth_service = service_for("authorization")
grant_row = next(g for g in store.rows("authorization")
                 if g["授权联编号"] == entry_h["授权联编号"])
auth_service.run_action(int(grant_row["id"]), "关闭授权")
ok, _ = authority.can_finalize(p9, "乙")
check("授权联关闭后乙也不能办结", ok is False)
# 概览统计包含新模块
overview = store.overview()
names = {m["name"] for m in overview["modules"]}
check("概览包含三个新模块", {"handover", "authorization", "offline_action"} <= names)

print(f"\n全部 {len(PASS)} 项断言通过。")
