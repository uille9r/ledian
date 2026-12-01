# Handoff · task-002

- 状态：READY_FOR_REVIEW
- 轮次 Round 1/6 ／ 分支 `task/task-002` ／ 开发 worktree `.worktrees/task-002`
- 基线 BASE_SHA `7eefae4ab2f3d439f5fb3ae8a5dc27a4fa923ba0` ／ 待审代码 HEAD_SHA `4e31270` ／ 遵循 AGENTS.md v6.1
- 依据：`codex/ledian-v1-spec` 分支的 `SPEC.md` 与 `TICKETS.md`（T01/T03/T05/T06/T07/T09/T10/T11）

## 1 目标与验收

目标：按 v1 规格把后端补齐到「团队局域网可用」的闭环，前端已合并的 `web/` 不改接口语义。

| # | 验收 | 命令 | 期望 | 结果 |
| --- | --- | --- | --- | --- |
| 1 | 迁移可重复执行、保留数据 | `Store(path)` 连续三次 | `schema_version=2`，成员不丢 | PASS |
| 2 | 账号与管理员能力 | `tests/test_backend_v1.py::AdminTests` | 首位成员为管理员；轮换邀请码后旧码 403；停用后登录 403 且原会话 401；重置口令一次性、成员 ID 与推荐记录保留 | PASS |
| 3 | 撤销关联 | `EventCardTests` | 撤销后条目重新独立可查、原文不丢；重复撤销 404 | PASS |
| 4 | 事件卡字段 | `EventCardTests` | `qualification_reason`、`total` 有值 | PASS |
| 5 | 帮我找 | `SearchTests` | 分源状态独立；匹配结果回填原卡；他人不可读未分享查询（403）；分享可被他人打开 | PASS |
| 6 | 48 小时追踪 | `TrackingTests` | 首次推荐建 tracking；窗口内归卡；跨过 48h 停止；重启按截止时间继续或结束 | PASS |
| 7 | 模型降级 | `ModelTests` | 请求体仅 title/summary/url；暂停后不再调用且规则路径不受影响 | PASS |
| 8 | 全量回归 | `python -m unittest discover -s tests -v` | 17 tests OK | PASS |

## 2 产物

- commits：`c540451` feat(backend)／`853f96d` test(backend)／`4e31270` docs
- 改动清单：

| 文件 | 增/删 | 说明 |
| --- | --- | --- |
| `ledian/migrations.py` | +178 | 新。user_version 版本化迁移，单事务 |
| `ledian/store.py` | +491/-75 | 管理员/邀请码/重置口令/审计、撤销关联快照、查询与分享、追踪、总数与入围原因 |
| `ledian/__main__.py` | +124/-18 | 新路由、邀请码哈希校验、查询线程、追踪线程、`--migrate`/`--promote` |
| `ledian/searchers.py` | +232 | 新。六平台搜索适配器 + Cookie 支持 + `probe` |
| `ledian/searches.py` | +52 | 新。并行查询、分源写结果 |
| `ledian/tracking.py` | +58 | 新。48 小时追踪轮次 |
| `ledian/model.py` | +78 | 新。模型辅助与额度暂停 |
| `ledian/ops.py` | +104 | 新。check/backup/restore |
| `scripts/*.cmd` | +4 文件 | start/check/backup/restore |
| `tests/test_backend_v1.py` | +300 | 新。10 个用例 |
| `docs/deployment.md`、`docs/search-sources.md`、`README.md` | 新/改 | 部署、来源实测、接口表 |

- 范围外改动：无（`web/` 未动）。

## 3 证据

- 基线：`git -C . rev-parse main` = `7eefae4…`，开工前 `git status --porcelain` 为空。
- 绿：`.workbuddy/evidence/task-002/r1-tests.txt`（`Ran 17 tests … OK`）
- 真实探针：`.workbuddy/evidence/task-002/r1-search-probe.json`（六平台全部 empty/blocked/error，未伪造结果）
- 端到端：临时库起服务实测 `GET /api/health`=200、`/` 与 `/login`=200、注册 201、`role=admin`、`POST /api/searches`=201 → `status=done` 且分源状态齐全、分享 200 → `/api/shares/{token}` 200。

## 4 契约与接口变更

新增（均向后兼容，未改旧字段语义）：

- `POST /api/events/{id}/unmerge`、`POST /api/events/{id}/share`
- `POST /api/searches`、`GET /api/searches/{id}`、`POST /api/searches/{id}/share`、`GET /api/shares/{token}`
- `POST /api/reset-password`
- `/api/admin/users`、`/api/admin/invite`、`/api/admin/users/{id}/disable|enable|reset-token`、`/api/admin/audit`、`/api/admin/tracking`、`/api/admin/model`
- 事件卡新增 `qualification_reason`、`merged_from`；`/api/events` 新增 `total`
- 注册返回体新增 `role`

行为变更：`register` 记录 `created_at`；首位成员自动成为管理员；邀请码改为入库哈希（管理员轮换后环境变量不再生效）。

## 5 未验证项

- T02 的真实榜外搜索：六个平台直连均被拦（详见 `docs/search-sources.md`）。链路用注入的假来源验证，真实可用性需在服务电脑带 Cookie 复跑 `python -m ledian.searchers`。
- Windows 开机自启与两台设备断网重连：需在目标机器演练（`docs/deployment.md` 给了步骤）。
- 前端「帮我找」页面尚未接新接口：本轮只交付后端。

## 6 已知风险

- R1：追踪与查询都会对平台发请求，频率受 `Tracker interval=900s`、单查询 6 次上限、成员 60 秒内 6 次查询限制约束；平台封禁仍可能导致来源长期 blocked。
- R2：`unmerge` 只恢复事件、原文与推荐；已发出的提醒保留在原卡，不重建（避免重复打扰）。
- R3：`searches` 表不自动清理，长期运行需定期归档（未做，见 §7 D2）。

## 7 已知缺陷

| ID | 级别 | 说明 | 状态 |
| --- | --- | --- | --- |
| D1 | P2 | 合并同一事件后，被合并卡原有的 `trackings` 行直接删除，追踪窗口以目标卡的首次推荐为准 | 接受（符合「首次推荐」语义），待 Owner 确认 |
| D2 | P3 | `searches`/`search_items` 无保留期清理 | 未修，建议下轮加 30 天归档 |

## 8 已排除的假设

- 「必应 RSS 可做 site: 兜底」→ 证伪：`site:` 被忽略，返回无关百科页，已删除该实现。
- 「m.weibo.cn 搜索接口免登录可用」→ 证伪：返回 Sina Visitor System。
- 「`i.news.qq.com` 现有接口可用」→ 证伪：HTTP 404。

## 9 下一步

- 唯一假设：真实来源需要登录态 Cookie 才能返回结果。
- 最小实验：在服务电脑导出微博/知乎 Cookie，跑 `python -m ledian.searchers "即梦视频 保持角色"`，把结果补进 `docs/search-sources.md`。
- 需 Owner：① 是否接受 D1；② 是否要正式 fresh 审查轮；③ 前端接 `帮我找` 的排期。

## 10 不要做什么

- 不要把 `codex/ledian-v1-spec` 分支整体合回 main（会把 `web/` 与模块化后端回退 4000+ 行）。
- 不要用环境变量覆盖管理员已轮换的邀请码。
- 不要把 `data/`、`data/backups/` 提交进仓库（已在 `.gitignore`）。

## 11 偏离记录

| 条款 | 理由 | 影响面 | 批准人 |
| --- | --- | --- | --- |
| §1.7 先红后绿（红与修复分两 commit） | 本轮为新增能力，无既有失败用例可先红 | 测试与实现同一分支，红证据缺失 | 待 Owner 追认 |
| §1.5 审查在 fresh worktree、审查者不看开发过程 | 同一 Agent 连续执行，未建独立审查树 | 自审强度弱于正式审查 | 待 Owner 决定是否补审 |
| §3 handoff 单独提交 | 与本文件同一 docs commit 提交，未拆 | 无 | 自查 |

## 12 批准与合并记录

- 批准人：待 Owner
- 合并：未合并，`main` 未动
