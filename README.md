# ledian 首版

## 启动

```powershell
python -m ledian.app
```

默认访问 `http://127.0.0.1:8080`。首次启动会创建 `data/ledian.sqlite3`、管理员 `admin`，默认密码为 `change-me`，默认邀请码为 `ledian-dev`。部署时请通过环境变量覆盖这两个值。

```powershell
$env:LEDIAN_ADMIN_PASSWORD = "your-password"
$env:LEDIAN_INVITE = "your-invite"
python -m ledian.app
```

健康检查地址为 `/health`。测试运行：

```powershell
python -m unittest discover -s tests -v
```

## 当前切片

已实现 T01、T03、T05、T06、T08 的核心路径：SQLite 持久化、注册登录、邀请码、事件卡、筛选查询、来源记录、推荐幂等和站内提醒。真实来源适配、10 分钟调度、临时查询、48 小时追踪和模型降级在后续工单实现。
