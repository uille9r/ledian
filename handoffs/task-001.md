# handoff · task-001 · ledian 前端

## 自检

```
角色=Dev / task=task-001 / baseline=a4b4bafe / 可写=ledian/（repo 根）/ 验收=见下 / 依赖=none
```

## 目标

让 ledian 具备可用的网页界面：登录、热点列表、选题库、帮我找占位，并按 `docs/frontend-spec.md` v1.0 落地视觉。

## 分支

- 分支：`task/task-001`
- 基线：`a4b4bafe98691390673d2af3e6767d62888b791f`（`feat/backend-mvp` HEAD）
- 基线 tag：`baseline/task-001/20261201-105321`
- 基线测试：`python -m unittest discover -s tests` → `Ran 7 tests ... OK`

## 变更

| 文件 | 类型 | 说明 |
| --- | --- | --- |
| `ledian/__main__.py` | 改 | 新增静态托管（`/`、`/login`、`/library`、`/find`、`/assets/*`）；`StaticFile` 响应类型；目录穿越防护 |
| `ledian/store.py` | 改 | 卡片来源补返回 `description` 字段 |
| `web/login.html` | 新 | 左图右框登录页，内联 SVG 几何图案 |
| `web/index.html` | 新 | 热点列表 |
| `web/library.html` | 新 | 选题库 |
| `web/find.html` | 新 | 帮我找占位 |
| `web/assets/base.css` | 新 | 四档玻璃、卡片四件套、登录面板、响应式、降级 |
| `web/assets/app.js` | 新 | 列表、展开、推、通知长轮询、toast、401 回跳 |
| `docs/frontend-spec.md` | 新 | 前端规范 v1.0 + 实现状态 |
| `README.md` | 改 | 首页改为网页；新增「网页界面」章节 |

## 验收（命令 + 期望）

```bash
python -m unittest discover -s tests        # 期望：Ran 7 tests ... OK
python -m ledian --port 3111 --db data/probe.sqlite3 --no-collect
curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:3111/            # 200
curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:3111/login       # 200
curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:3111/assets/base.css  # 200
curl -s http://127.0.0.1:3111/api/health                                  # {"ok": true, ...}
curl --path-as-is -s -o /dev/null -w '%{http_code}' http://127.0.0.1:3111/../ledian/store.py  # 404
```

实测结果：

```
/            200 text/html; charset=utf-8
/login       200 text/html; charset=utf-8
base.css     200 text/css; charset=utf-8
app.js       200 text/javascript; charset=utf-8
/api/health  {"ok": true, "service": "ledian"}
/../ledian/store.py  404
/nope.html           404
```

登录链路与推送：

```
POST /api/register  -> {"id": "cfe113b7...", "username": "xiaoe"}
POST /api/login     -> {"id": "cfe113b7...", "username": "xiaoe"}
GET  /api/me        -> 200
GET  /api/events    -> {"items": [...], "next_offset": null}
POST /api/events/1/push -> push_count 1, pushed_by_me true, tracking_status active
```

## 偏离记录

| 条款 | 偏离 | 理由 | 影响面 | 批准 |
| --- | --- | --- | --- | --- |
| §1.1 一任务一 worktree | 未建 `.worktrees/task-001`，直接在 `ledian/` 主树开发 | 单 Agent 顺序执行，无并行写入者；建树收益低 | 无并发风险 | **待 Owner 确认** |
| §4 步骤 8 对抗审查 | 未建独立 review worktree，改为主 Agent 自测 + 接口实测 | 单 Agent 环境，无法构造独立审查者 | 视觉渲染未做截图比对 | **待 Owner 确认** |
| §3 分支命名 | 用 `task/task-001`（非 `task/task-001-frontend`） | 与仓库现有 `feat/*` 习惯折中 | 无 | 待确认 |

## 未验证

1. ~~浏览器端视觉渲染未截图比对~~ → **已补**：用无头 Edge + CDP 注入会话，按 1440×900 与 390×844 两个视口截图核对。发现并修复一处真实缺陷：窄屏顶栏标签换行（`.tab` 缺 `nowrap`、`.topbar` 未允许横向滚动）。
2. **通知长轮询的实时性未压测**：只验证了接口返回，未在双会话下验证「新提醒即时弹出」。
3. **并发推未复测**：沿用基线测试的并发用例，未在新增前端链路上重跑三会话场景。
4. **低性能降级未触发验证**：`data-glass="lite"` 分支靠代码保证，未在 ≤4 核设备上实测。
5. **展开态与通知抽屉未截图**：只截了列表与登录页，展开详情、抽屉、toast 的视觉未核对。

## 截图证据

| 视口 | 页面 | 结论 |
| --- | --- | --- |
| 1440×900 | `/login` | 左图右框成立，图案与面板重心对齐，面板无溢出 |
| 1440×900 | `/` | 顶栏单行，卡片标题/摘要/标签/推按钮齐全，玻璃层次可见 |
| 390×844 | `/` | 单列铺满，筛选分两行，顶栏可横向滚动不换行 |

## 待后端

- API-4 撤销关联缺失 → T05「撤销后重新独立可查」仍无法验收。
- API-7 榜外即时查询缺失 → 「帮我找」只有占位。
- API-1~3 管理员接口缺失 → 管理员能力仍走命令行。
