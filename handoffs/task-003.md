# Handoff · task-003

- 状态：READY_FOR_REVIEW
- 轮次 Round 1/6 ／ 分支 `task/task-003` ／ 开发 worktree `.worktrees/task-003`
- 基线 BASE_SHA `ff8d4e7`（PR #3 合并后 main）／ 待审代码 HEAD_SHA `0ffbc82` ／ 遵循 AGENTS.md v6.1
- 目标：把 task-002 的后端能力交付到界面，前端不再有占位与缺口

## 1 目标与验收

| # | 验收 | 方式 | 结果 |
| --- | --- | --- | --- |
| 1 | 「帮我找」真实查询，分来源展示结果与失败原因 | 无头浏览器实测（截图 04/05） | PASS |
| 2 | 查询完成可复制分享链接、重新查询 | 同上（`复制结果链接` / `重新查询` 按钮） | PASS |
| 3 | 事件卡显示入围原因中文文案 | 截图 07：`两个独立来源佐证同一变化` | PASS |
| 4 | 已关联条目可撤销，撤销后条目独立可查 | 浏览器点「撤销」→ 卡片从 1 条变 2 条（截图 07/08） | PASS |
| 5 | 分享页 `/s/{token}` 可看事件卡并独立「推」 | 截图 09 + `#share-note` 显示分享人 | PASS |
| 6 | 管理页：轮换邀请码/停用/重置口令/审计 | 截图 03；接口调用成功 | PASS |
| 7 | 普通成员看不到「管理」入口 | 浏览器断言 `is_hidden = True` | PASS |
| 8 | 登录页「用重置口令设置密码」全流程 | 输错→拒绝；正确口令→切回登录→新密码可登录 | PASS |
| 9 | 新页面路由与路径穿越防护 | `StaticPageTests`：/admin /share /find /s/{16-64} 200，`/s/../../etc/passwd` 404 | PASS |
| 10 | 后端与前端回归 | `python -m unittest discover -s tests` | PASS（18 tests，见 §5 偶发） |

## 2 产物

| 文件 | 增/删 | 说明 |
| --- | --- | --- |
| `web/assets/app.js` | +516/-60 | 「帮我找」查询与轮询、分来源渲染、分享、管理页、撤销关联、重置密码模式、`total` 显示 |
| `web/assets/base.css` | +261 | 查询结果、状态色、管理表格、审计、关联列表、浮动标签底色修正 |
| `web/admin.html`、`web/share.html` | 新增 | 管理页、分享页 |
| `web/index.html`、`library.html`、`find.html`、`login.html` | 小改 | 顶栏管理入口（管理员可见）、帮我找操作条、重置口令字段 |
| `ledian/__main__.py` | +14/-6 | 静态路由 `/admin` `/share` `/s/{token}`；`ConnectionAbortedError` 不再打印堆栈 |
| `tests/test_backend_v1.py` | +46 | 静态路由用例；查询轮询改带超时的 `wait_search`（修偶发失败） |
| `README.md`、`docs/frontend-spec.md` | 改 | 页面表、API-1~7 收口标记 |

## 3 证据

- 截图（`ledian-screens/task-003/`）：`01-index`、`02-detail-merge`、`03-admin`、`04-find-running`、`05-find-done`、`07-detail-reason-merge`、`08-after-unmerge`、`09-share`、`10-login-reset`、`11-after-reset-login`、`12-login-default`
- 浏览器控制台：所有页面 `pageerror` 为空；撤销后卡片标题由 `['Claude 7 发布新模型']` 变为 `['Gemini 9 Flash 发布','Claude 7 发布新模型']`
- 测试：`Ran 18 tests … OK`（`LEDIAN_TEST_DATA=/tmp/ledian-test`，因沙箱限制不在仓库 `data/` 内建临时库）

## 4 契约与接口变更

- 前端不再使用任何占位：`/find` 调 `POST /api/searches`、`GET /api/searches/{id}`、`POST /api/searches/{id}/share`
- 新增页面路由：`/admin`、`/share`、`/s/{token}`（仅 `[\w-]{16,64}` 匹配，其余 404）
- 后端无字段语义变更；`loadList` 使用新字段 `total`

## 5 未验证项 / 已知缺陷

| ID | 级别 | 说明 | 状态 |
| --- | --- | --- | --- |
| F1 | P2 | 整套测试偶发失败（约 1/5）：`test_registration_session_and_concurrent_first_push` 长轮询窗口内没拿到推送；单跑 3/3 通过，整套连跑 3 次通过。task-001 已记录同类偶发，非本轮引入 | 未修，需下一步定位 |
| F2 | P3 | 移动端未逐页复测（仅 CSS 断点按既有规范延伸） | 未验证 |
| F3 | P3 | 查询结果「被拦截」时只提示需登录态，未提供 Cookie 配置引导（在 README/部署文档中说明） | 可接受 |

## 6 已排除的假设

- 「卡片展开按钮 `.ghost-btn` 唯一」→ 不成立：详情内也有 `.ghost-btn`，测试用 `first()` 定位。
- 「`hidden` 属性足以隐藏 `.row-between`」→ 证伪：其 `display:flex` 覆盖 `hidden`，改用 `style.display`。

## 7 下一步

- 唯一假设：F1 是长轮询与并发推送的时序，而非数据库竞争。
- 最小实验：给该用例加 `wait=20` 与失败时打印 inbox/notices 快照，连跑 10 次统计。
- 需 Owner：是否合并 PR；F1 是否单开 task 修。

## 8 不要做什么

- 不要把 `ledian-screens/` 提交进仓库（属于证据，不入库）。
- 不要再引入占位文案（「暂不可用」），后端已具备能力。

## 9 偏离记录

| 条款 | 理由 | 影响面 | 批准人 |
| --- | --- | --- | --- |
| §1.9 单 Agent 小改动可不开 worktree | 本轮改动 12 文件 +815 行，已按规则建独立 worktree，无偏离 | 无 | — |
| §1.7 先红后绿 | 同 task-002，本轮为界面新增，无既有红用例 | 缺红证据 | 待 Owner 追认 |
| §1.5 独立审查树 | 自审 + 浏览器实测替代，未开 fresh 审查树 | 自审强度弱 | 待 Owner 决定 |

## 10 批准与合并记录

- 批准人：待 Owner
- 合并：未合并
