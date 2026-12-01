# 榜外搜索来源实测记录（T02 部分）

- 日期：2026-12-01
- 查询词：`即梦视频 保持角色一致`
- 命令：`python -m ledian.searchers "即梦视频 保持角色一致"`
- 环境：Windows 11，Python 3.13，服务电脑直连（无 Cookie）

## 原始结果

| 来源 | 状态 | 说明 |
| --- | --- | --- |
| 微博 | empty | `s.weibo.com` 返回访客/登录引导页，无结果节点 |
| 知乎 | blocked | `api/v4/search_v3` 返回 HTTP 403，需要签名与登录态 |
| 抖音 | empty | 搜索页为前端渲染，抓不到条目 |
| 今日头条 | error | 页面超过 1.5 MB 且为脚本壳 |
| 澎湃新闻 | timeout | `searchResult` 12 秒未返回 |
| 腾讯新闻 | error | 搜索接口返回 HTTP 404（接口已变更） |

另测：`m.weibo.cn` 搜索接口返回 Sina Visitor System（需要 Cookie）；`www.bing.com/search?format=rss` 会忽略 `site:` 限定，返回无关结果，已从代码移除，避免给出错误数据。

## 结论

1. 六个平台的搜索都需要登录态、反爬签名或前端渲染，服务电脑直连无法直接取得榜外结果。
2. 因此 `ledian/searchers.py` 只承诺「可观测」：单源被拦、超时、空结果都以状态返回，接口按来源展示，不影响采集、推荐、追踪与其余功能。
3. 可用的接入方式是配置各平台 Cookie（`LEDIAN_COOKIE_WEIBO` / `LEDIAN_COOKIE_ZHIHU` / `LEDIAN_COOKIE_DOUYIN` / `LEDIAN_COOKIE_TOUTIAO`），由团队在服务电脑上登录后长期保留。
4. 「帮我找」与 48 小时追踪的链路已完整实现并用注入的假来源验证（`tests/test_backend_v1.py`：分源失败隔离、匹配结果回填原卡、分享权限、窗口内追踪、到期停止、停机恢复）。

## 待办（需要真实环境）

- 在目标服务电脑上带 Cookie 复跑 `python -m ledian.searchers`，把结果补进本文件。
- 若长期不可用，需与 Owner 决策：自建跳板代理、改用付费来源，或把「帮我找」限定为已配置成功的平台。
