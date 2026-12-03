# 案例归因台

本地文本分类模型根据标注案例判断问题归属类别，展示判断依据，并将低置信度预测交给人工复核。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/views/PredictionDetailView.vue 预测详情（授权联/纠错材料/发起复核）
│   ├── src/data/modules.ts              业务模块配置（含交接、授权联、离线登记）
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/prediction.py 预测详情授权联与纠错材料专用接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/authority.py 预测复核授权联的共享权限判定
│   ├── app/services/base.py     共享服务骨架（跨模块事务声明）
│   ├── app/store.py          内存数据仓库（sqlite 持久化）与示例数据
│   └── tests/                交接场景、并发一致性与 HTTP 冒烟测试
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 案例登记 | `case` | 案例 | 案例描述、收集渠道、收件日期 |
| 分类树 | `category` | 类别 | 类别名称、父级类别、判定说明 |
| 标注样本 | `annotation` | 标注样本 | 案例编号、标注类别、标注人员 |
| 模型版本 | `model` | 模型版本 | 版本号、训练日期、训练样本数 |
| 预测结果 | `prediction` | 预测结果 | 案例编号、预测类别、置信度 |
| 置信度规则 | `confidence` | 置信度规则 | 规则名称、最低阈值、适用类别 |
| 人工复核 | `review` | 人工复核 | 预测编号、复核人员、复核意见 |
| 纠错反馈 | `feedback` | 纠错反馈 | 预测编号、错误说明、正确类别 |
| 性能指标 | `metric` | 性能指标 | 指标名称、当前值、基线值 |
| 实体提取 | `entity` | 实体提取 | 案例编号、实体名称、实体类型 |
| 关键词映射 | `keyword` | 关键词映射 | 关键词、映射类别、权重系数 |
| 批量处理 | `batch` | 批量处理 | 任务名称、案例数量、开始时间 |
| 数据来源 | `source` | 数据来源 | 来源名称、来源类型、接入方式 |
| 导出报告 | `export` | 导出报告 | 报告名称、时间范围、包含类别 |
| 审计追踪 | `audit` | 审计追踪 | 操作时间、操作类型、操作人员 |
| 阈值配置 | `threshold` | 阈值配置 | 配置名称、阈值参数、生效范围 |
| 重训触发 | `retrain` | 重训触发 | 触发原因、触发时间、新增样本数 |
| 对比视图 | `comparison` | 对比视图 | 对比名称、版本A、版本B |
| 标签建议 | `tag` | 标签建议 | 案例编号、建议标签、关联案例 |
| 超时提醒 | `overdue` | 超时提醒 | 案例编号、超时时长、提醒次数 |
| 复核交接 | `handover` | 复核交接单 | 预测编号、原经办人、继任经办人、交接原因 |
| 预测复核授权联 | `authorization` | 授权联 | 授权联编号、预测编号、继任经办人、授权范围、交接时原决定 |
| 离线动作登记 | `offline_action` | 离线动作 | 预测编号、登记人员、动作类型、核验结果 |

## 复核交接与授权联

主管安排换岗后，在「复核交接」登记交接单并执行「生效交接」，系统在同一事务内：

1. 关闭该预测此前仍有效的授权联；
2. 签发一张新的**预测复核授权联**，授权范围只覆盖交接单指向的那一次预测，
   同案例的其他轮次没有列入交接单，仍归原经办人；
3. 回写预测记录的当前经办人，并在授权联上快照交接时的原决定。

办理权限统一由 `app/services/authority.py` 按授权联判定：

- 无有效授权联时，仅预测负责人可办结；
- 有有效授权联时，仅继任经办人可办结，原经办人和其他人只能查询已有决定；
- 同一预测已有有效复核结论后，任何办结（含迟到的离线回执）一律拦截，
  案件始终只保留一个有效结论。

「离线动作登记」支持纠错工作台离线先登记、复联后执行「复联核验」，
核验结果只可能是 **获准确认 / 越权退回 / 已转办**，并把获准确认的办结
正式落到复核或纠错模块。预测详情页（预测结果列表 → 授权联/纠错材料）
聚合授权联视图、纠错材料的授权身份追溯，并可直接发起人工复核。

### 后端测试

```bash
cd backend
WORKBENCH_DB=/tmp/wb-test.sqlite3 PYTHONPATH=. .venv/bin/python tests/test_handover_scenario.py
PYTHONPATH=. .venv/bin/python tests/test_concurrency.py   # 真实线程并发办结
# HTTP 冒烟需先启动服务，再执行 tests/http_smoke.py
```

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
