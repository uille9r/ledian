# ledian

团队局域网 AI 热点选题库。本分支提供 Python 后端、SQLite 存储、采集任务和 JSON API。

## 在 Windows 启动

需要 Python 3.12 或更新版本。用 PowerShell 在仓库目录运行：

```powershell
$env:LEDIAN_INVITE_CODE = Read-Host '输入团队邀请码（至少 8 个字符）'
python -m ledian --host 0.0.0.0 --port 3000
```

- 默认数据文件是 `data/ledian.sqlite3`。重启时继续使用同一个数据文件。
- 先在服务电脑打开 `http://127.0.0.1:3000/api/health`，再用同网设备访问 `http://<服务电脑内网 IP>:3000/api/health`。在路由器为服务电脑保留 DHCP 地址，并在 Windows 专用网络的防火墙中放行所选端口。仅在信任的局域网使用 HTTP。已有 HTTPS 反向代理时可加 `--secure-cookie`。
- 首页 `/` 直接打开网页应用（登录后进入热点列表）。健康检查改在 `/api/health`。
- 服务启动即采集，之后每 10 分钟运行一轮。服务电脑关机或休眠时暂停采集，48 小时窗口仍按首次推荐的时间计算。

## 网页界面

前端在 `web/`，原生 ES 模块与手写 CSS，**无构建步骤**，由同一个 Python 进程托管：

| 路径 | 页面 |
| --- | --- |
| `/login` | 登录 / 注册（邀请码） |
| `/` | 热点列表：全部 / 关注产品 / AI 行业，近 7 或 30 天，按平台筛选 |
| `/library` | 选题库：已入库，按追踪中 / 已结束筛选 |
| `/find` | 帮我找（榜外即时查询） |

- 事件卡左下角「推」首次点击即入库并启动 48 小时追踪；展开可看入围原因与全部来源。
- 站内提醒走 `/api/notifications?wait=20` 长轮询，未读数显示在顶栏铃铛上。
- 视觉规范见 `docs/frontend-spec.md`；玻璃在低性能设备上自动降为无模糊版本（`data-glass="lite"`）。
- 「帮我找」调用 `POST /api/searches` 并行查询各平台榜外内容，每个来源的结果与失败原因独立返回，可生成站内分享链接。

## 数据源

微博、知乎、抖音、今日头条、澎湃新闻和腾讯新闻使用自托管的 [DailyHotApi](https://github.com/imsyy/DailyHotApi)。默认地址为 `http://127.0.0.1:6688`，可设置 `LEDIAN_HOT_API` 或传 `--hot-api` 修改。若已有 Docker，DailyHotApi 的项目首页提供部署方式。只验证 API 时可先加 `--no-collect`。

微博主源出错时，读取 [hot-search-crawler 的公开微博榜单快照](https://github.com/solarhell/hot-search-crawler#输出结构)。仅使用 45 分钟内的成功快照，可通过 `--weibo-snapshot` 指定其他兼容快照地址。

OpenAI、Google AI、OpenAI／Claude／DeepSeek 状态页以及 Kimi Code 公开版本发布通过 RSS 或 Atom 读取。Grok、即梦和其余产品更新目前从热榜及已配置的新闻订阅发现。其他公开 RSS／Atom 可以通过 `--sources-file` 或 `LEDIAN_SOURCES_FILE` 添加。文件内容为 JSON 数组，每项包含唯一的 `id`、显示用的 `name`、订阅 `url`，以及可选的 `official`。只有团队核对过的一手源才设为官方。当前官方提醒要求原文与订阅源同域，且发布时间在最近 48 小时内。

```powershell
python -m ledian --collect-once --db data/probe.sqlite3
```

命令逐个输出来源的条数或失败原因。单个源失败时，页面仍可通过 API 读取其他来源及各自最近的成功时间。

## API

写入接口使用 JSON。登录后，浏览器通过会话 Cookie 识别成员。空正文的写入操作传 `{}`。

| 方法与路径 | 用途 |
| --- | --- |
| `GET /api/health` | 检查服务是否在线 |
| `POST /api/register` | 传 `invite`、`username`、`password` 进行注册 |
| `POST /api/login` | 传 `username`、`password` 登录，返回会话 Cookie |
| `GET /api/me`、`POST /api/logout` | 查看成员身份、退出登录 |
| `GET /api/sources` | 查看各来源的采集状态和最近成功时间 |
| `GET /api/watch`、`PUT /api/watch` | 查看或更新共享关注名单，值是「产品名 → 别名数组」 |
| `GET /api/events` | 搜索与筛选事件 |
| `GET /api/events/{id}` | 查看事件、来源链接、推荐人数及追踪状态 |
| `POST /api/events/{id}/push` | 推荐事件并在首次推荐时启动追踪 |
| `POST /api/events/{id}/merge` | 传另一条事件的 `event_id`，将其关联到当前卡 |
| `POST /api/events/{id}/unmerge` | 传 `merge_id`（事件卡的 `merged_from[].merge_id`），撤销关联并恢复独立事件 |
| `POST /api/events/{id}/share` | 生成该事件的站内分享链接 |
| `POST /api/searches` | 传 `q` 发起榜外即时查询，返回查询 ID |
| `GET /api/searches/{id}` | 取查询进度与结果，`sources[].status` 为 ok／empty／blocked／timeout／error／unsupported |
| `POST /api/find`、`GET /api/find/{id}` | 与 `/api/searches` 同构的别名（前端规范 API-7 约定名），限流、鉴权、越权 403 完全一致 |
| `POST /api/searches/{id}/share` | 生成查询结果的站内分享链接 |
| `GET /api/shares/{token}` | 打开分享（需登录），返回 `kind=search` 或 `kind=event` |
| `POST /api/reset-password` | 传 `username`、`token`、`password`，用管理员发放的一次性口令重置密码 |
| `GET /api/admin/users` | 成员列表（含角色、启用状态） |
| `POST /api/admin/invite` | 轮换团队邀请码，返回新邀请码（仅此一次） |
| `POST /api/admin/users/{id}/disable`、`/enable` | 停用或恢复成员，停用会立即失效其会话 |
| `POST /api/admin/users/{id}/reset-token` | 发放一次性重置口令（30 分钟有效） |
| `GET /api/admin/audit` | 管理员操作审计日志 |
| `GET /api/admin/tracking` | 查看 48 小时追踪任务状态 |
| `GET /api/admin/model`、`POST /api/admin/model/retry` | 查看模型辅助状态、额度恢复后解除暂停 |
| `GET /api/notifications` | 获取当前成员的通知，可设 `after` 为上一条通知 ID、`unread=1` 只取未读、`wait=20` 等待新通知 |
| `POST /api/notifications/{id}/read` | 标记当前成员的通知为已读 |

事件查询支持 `q`（空格分隔多个词）、`scope=recent|qualified|saved`、`category=all|product|industry`、`source`、`since`、`until`、`tracking=active|ended`、`limit` 和 `offset`。时间以 Unix 秒或带时区的 ISO 时间表示，`until` 不含结束时刻。近期与新入围默认查最近 7 天，已入库默认查全部。

自动归并使用相同原文链接、相同规范化标题，或含相同模型版本和事件动作的相近标题。重复标题和共同原文不会单独构成两个独立信号。连续两轮升温的初版阈值为每轮至少上升 3 名。手动合并时，被并方若还在 48 小时追踪中，追踪会跟随迁移到目标卡并保留更晚的到期时间。48 小时追踪在常规采集结果中优先关联同一事件的条目，覆盖程度取决于各来源进入榜单或订阅的内容。

## 部署与运维

```cmd
scripts\start.cmd                  :: 设置邀请码后启动（先跑迁移）
scripts\worker.cmd                 :: 只跑采集与追踪，不开端口（可选，计划任务用）
scripts\check.cmd                  :: 数据库完整性、表结构、追踪任务
scripts\backup.cmd                 :: 备份到 data\backups
scripts\restore.cmd <备份文件>      :: 恢复，恢复前自动保留当前库
python -m ledian --migrate         :: 只跑迁移
python -m ledian --promote <账号>   :: 把已有成员提升为管理员
python -m ledian --worker --rounds 1  :: 跑一轮采集+追踪后退出
```

- 首位注册的成员自动成为管理员；也可用 `LEDIAN_ADMIN_USERNAME` 或 `--promote` 指定。
- 邀请码首次由 `LEDIAN_INVITE_CODE` 注入，管理员轮换后以数据库中的哈希为准，重启不回退到环境变量。
- 数据库版本记录在 `PRAGMA user_version`，迁移在单事务内执行，失败不会留下半套结构。
- 部署细节（DHCP 保留、防火墙、开机自启、备份演练）见 `docs/deployment.md`。

## 榜外搜索的来源限制

`ledian/searchers.py` 为微博、知乎、抖音、今日头条、澎湃新闻和腾讯新闻各提供一个适配器，可用 `python -m ledian.searchers "查询词"` 实测并打印每个来源的状态。2026-12-01 在本机实测：知乎返回 403、抖音与微博为访客页、头条与腾讯新闻接口不可用、澎湃超时。多数平台需要登录态或反爬签名，服务电脑直连时拿不到结果。

因此：

- 各来源可配置 Cookie：`LEDIAN_COOKIE_WEIBO`、`LEDIAN_COOKIE_ZHIHU`、`LEDIAN_COOKIE_DOUYIN`、`LEDIAN_COOKIE_TOUTIAO`。
- 未配置或被拦时，接口按来源返回 `blocked` / `timeout` / `empty`，前端分来源显示，不影响其他来源与其余功能。
- 实测记录见 `docs/search-sources.md`。没有可用来源前，「帮我找」只展示状态，不伪造结果。

## 验证

```powershell
python -m unittest discover -s tests -v
```

测试覆盖本机 HTTP 注册登录、并发推荐去重、未读状态持久化、多个来源的失败隔离、官方提醒去重、迁移可重复执行、管理员停用/轮换/重置口令、撤销关联、榜外查询的分源失败与分享、48 小时追踪与停机恢复、模型额度降级。上线时用两台设备联调固定地址、登录和即时通知，再在实际网络中验证各数据源。
