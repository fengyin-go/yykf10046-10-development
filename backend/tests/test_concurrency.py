"""并发办结压测：甲、乙两个线程同时确认同一预测，最终只能有一个有效结论。"""
from __future__ import annotations

import os
import tempfile
import threading

_tmp = tempfile.mkdtemp(prefix="wb-conc-")
os.environ["WORKBENCH_DB"] = os.path.join(_tmp, "conc.sqlite3")

from app.services import authority, service_for  # noqa: E402

pred = service_for("prediction")
review = service_for("review")
handover = service_for("handover")

# 准备：一个待确认预测，交接给乙，甲、乙各有一张复核单
entry, _ = pred.create_entry({
    "案例编号": "CONC-1", "预测类别": "物流", "置信度": "40",
    "模型版本": "MODE-0003", "负责人": "甲",
})
h, _ = handover.create_entry({
    "交接单编号": "HAND-CONC-1", "预测编号": "CONC-1", "案例编号": "CONC-1",
    "原经办人": "甲", "继任经办人": "乙", "交接原因": "换岗",
})
handover.run_action(int(h["id"]), "生效交接")

rv_a, _ = review.create_entry({
    "预测编号": "CONC-1", "复核人员": "甲", "复核意见": "甲并发", "最终类别": "物流",
})
rv_b, _ = review.create_entry({
    "预测编号": "CONC-1", "复核人员": "乙", "复核意见": "乙并发", "最终类别": "物流",
})

results: list[tuple[str, bool, str]] = []
barrier = threading.Barrier(2)


def worker(person: str, review_id: int) -> None:
    barrier.wait()  # 尽量让两个动作同时撞上写事务
    _, message = review.run_action(review_id, "确认复核", person)
    ok = authority.effective_review("CONC-1") is not None
    results.append((person, ok, message))


t1 = threading.Thread(target=worker, args=("甲", int(rv_a["id"])))
t2 = threading.Thread(target=worker, args=("乙", int(rv_b["id"])))
t1.start(); t2.start(); t1.join(); t2.join()

confirmed = [r for r in service_for("review").list_entries()[0]
             if r.get("预测编号") == "CONC-1" and r.get("status") == "已确认"]
print("并发结果：")
for person, _, message in results:
    print(f"  {person}: {message}")
assert len(confirmed) == 1, f"有效复核结论数量应为1，实际 {len(confirmed)}"
winner = confirmed[0]["复核人员"]
print(f"唯一有效结论的办理人：{winner}")
assert winner == "乙", "授权联指向乙，胜出者必须是乙"
# 甲的单据必须保持未办结
jia = next(r for r in service_for("review").list_entries()[0] if r["id"] == rv_a["id"])
assert jia["status"] != "已确认" and jia["abnormal"] is True
print("甲的单据状态：", jia["status"], "| abnormal =", jia["abnormal"])
print("\n并发一致性校验通过：只保留一个有效结论，且归属授权联继任经办人。")
