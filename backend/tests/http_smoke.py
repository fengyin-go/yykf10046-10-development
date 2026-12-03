"""HTTP 全链路冒烟：验证真实接口（含 operator 透传、路由顺序、动作回执）。"""
import json
import urllib.request

BASE = "http://127.0.0.1:8012/api"


def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode())


# 1. 交接单登记并生效
status, res = call("POST", "/handover", {"values": {
    "交接单编号": "HAND-HTTP-1", "预测编号": "PRED-LOG-R1", "案例编号": "CASE-LOG-100",
    "原经办人": "甲", "继任经办人": "乙", "交接原因": "HTTP冒烟换岗",
}})
assert status == 200 and res["ok"], res
hid = res["entry"]["id"]
# R1 在种子里已有有效授权联，先作废旧联场景不适用；这里用全新预测更干净
status, res = call("POST", "/prediction", {"values": {
    "案例编号": "PRED-HTTP-1", "预测类别": "物流", "置信度": "40",
    "模型版本": "MODE-0003", "负责人": "甲",
}})
assert res["ok"], res
status, res = call("POST", "/handover", {"values": {
    "交接单编号": "HAND-HTTP-2", "预测编号": "PRED-HTTP-1", "案例编号": "CASE-HTTP",
    "原经办人": "甲", "继任经办人": "乙", "交接原因": "HTTP冒烟换岗",
}})
hid2 = res["entry"]["id"]
status, res = call("POST", f"/handover/{hid2}/actions", {"action": "生效交接"})
assert status == 200 and res["ok"], res
grant_no = res["entry"]["授权联编号"]
print("✓ 交接生效接口：", res["message"], grant_no)

# 2. 授权联详情接口
status, res = call("GET", "/prediction/PRED-HTTP-1/authorization")
assert status == 200 and res["当前经办人"] == "乙" and res["有效授权联"]["授权联编号"] == grant_no
print("✓ 授权联接口：当前经办人", res["当前经办人"], "| 可办结", res["可办动作"]["可办结"])

# 3. 越权动作被拦截（ok=false 但 HTTP 200）
status, res = call("POST", "/review", {"values": {
    "预测编号": "PRED-HTTP-1", "复核人员": "甲", "复核意见": "甲越权", "最终类别": "物流",
}})
rid = res["entry"]["id"]
status, res = call("POST", f"/review/{rid}/actions", {"action": "确认复核", "operator": "甲"})
assert status == 200 and res["ok"] is False and "越权办结已拦截" in res["message"], res
print("✓ 越权拦截接口：", res["message"])

# 4. 乙办结成功
status, res = call("POST", f"/review/{rid}/actions", {"action": "确认复核", "operator": "乙"})
assert res["ok"] and res["entry"]["实际授权身份"] == "乙", res
print("✓ 授权办结接口：", res["message"])

# 5. 纠错材料追溯
status, res = call("GET", "/prediction/PRED-HTTP-1/correction-materials")
traced = [m for m in res["复核材料"] if m["实际授权身份"] == "乙"]
assert traced and traced[0]["授权联"]["继任经办人"] == "乙"
print("✓ 纠错材料追溯接口：授权身份", traced[0]["实际授权身份"])

# 6. 离线登记 + 复联核验
status, res = call("POST", "/offline_action", {"values": {
    "离线编号": "OFFL-HTTP-1", "预测编号": "PRED-LOG-R2",
    "登记人员": "甲", "动作类型": "确认复核", "登记时间": "2026-12-02",
    "最终类别": "物流",
}})
oid = res["entry"]["id"]
status, res = call("POST", f"/offline_action/{oid}/actions", {"action": "复联核验"})
assert res["ok"] and res["entry"]["status"] == "获准确认", res
print("✓ 离线核验接口：", res["entry"]["status"], "|", res["message"])

# 7. 通用列表接口对新模块可用
status, res = call("GET", "/authorization?size=5")
assert status == 200 and res["total"] >= 1
print("✓ 授权联列表接口：total =", res["total"])

print("\nHTTP 冒烟全部通过。")
