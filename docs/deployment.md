# 局域网部署与备份（T11）

目标：团队局域网内一台常开的 Windows 电脑运行 ledian，成员用固定书签访问。

## 1. 准备

- Python 3.12+，无需安装任何第三方包。
- 仓库放在固定目录，例如 `D:\ledian`。
- 服务电脑在路由器上做 DHCP 地址保留，记下内网 IP，例如 `192.168.1.20`。
- Windows 防火墙放行所选端口（默认 3000），仅限「专用网络」：
  `netsh advfirewall firewall add rule name="ledian" dir=in action=allow protocol=TCP localport=3000 profile=private`

## 2. 启动

```cmd
cd /d D:\ledian
set LEDIAN_INVITE_CODE=团队邀请码至少八位
set LEDIAN_PORT=3000
scripts\start.cmd
```

`start.cmd` 先执行迁移，再启动服务并同时开启采集与追踪线程。

- 本机自检：`http://127.0.0.1:3000/api/health`
- 其他设备：`http://192.168.1.20:3000/api/health`
- 成员书签统一使用 `http://192.168.1.20:3000/`

### 只采集、不提供服务（可选）

服务进程里已经跑着采集与追踪线程；如果想让采集和 Web 服务分开部署，用
worker 模式：不监听端口，按间隔循环「采集 + 48 小时追踪」，数据写同一个库。

```cmd
python -m ledian --worker --interval 600
```

- `--interval` 轮次间隔秒数，默认 600（或环境变量 `LEDIAN_INTERVAL`）。
- `--rounds N` 只跑 N 轮后退出，适合交给任务计划程序按小时触发。
- 指定 `--db` 时务必和 Web 服务指向同一个库，否则两边数据不互通。
- 单轮或单源失败只记日志、不影响下一轮；退出码 0 表示循环正常结束。

## 3. 管理员

- 首位注册成员自动成为管理员。
- 已有账号提升：`python -m ledian --promote 账号名`
- 管理员接口：轮换邀请码、停用/恢复成员、发放一次性重置口令、查看审计日志。
- 轮换邀请码后，旧码立即失效；哈希存数据库，重启不会回退到环境变量。

## 4. 日志与自启

- 建议用「任务计划程序」在登录时运行 `scripts\start.cmd`，并把输出重定向到文件：
  `scripts\start.cmd >> data\logs\server.log 2>&1`（先建好 `data\logs`）。
- 异常退出后由任务计划程序「如果任务失败，重新启动」兜底。
- 健康检查：`scripts\check.cmd` 返回 `"ok": true` 视为正常。

## 5. 备份

```cmd
scripts\backup.cmd
```

使用 SQLite 在线备份接口写入 `data\backups\ledian-<时间戳>.sqlite3`，服务运行中也可备份。

建议每天一次（任务计划程序），并定期把备份拷到另一台设备。

## 6. 恢复演练

1. 停止服务（关闭窗口或结束 python 进程）。
2. `scripts\restore.cmd "data\backups\ledian-20261201-120000.sqlite3"`
3. 恢复前会自动把当前库另存为 `ledian.before-restore-<时间戳>.sqlite3`。
4. `scripts\check.cmd` 确认 `ok: true`，再启动服务。
5. 验证：成员 ID、推荐记录、未读状态、历史事件与来源链接仍在。

> Windows 上服务运行时会持有数据库句柄，恢复动作请在停服状态执行；`restore.cmd` 采用 SQLite 备份接口写入，不依赖文件重命名。

## 7. 已知限制

- 服务电脑关机或休眠期间，访问、采集、追踪和提醒全部暂停；恢复后 48 小时窗口按自然时间判断，已过期则结束追踪。
- 仅内网使用 HTTP。需要 HTTPS 时在前面挂反向代理，并给 `python -m ledian` 加 `--secure-cookie`。
- 榜外搜索受平台反爬限制，见 `docs/search-sources.md`。
