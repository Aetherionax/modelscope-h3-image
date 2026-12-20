# 错误处理

失败时 stdout 为 `{"ok":false,"error":{"code","message","retryable",...}}`，退出码非零。

| `error.code` | 退出码 | Agent 动作 |
|---|---:|---|
| `AUTH_MISSING` / `AUTH_INVALID_FORMAT` | 3 | 已尝试本地窗口但未完成，或环境无法弹窗；让用户运行 `auth set`，或由宿主注入环境变量 |
| `CREDENTIAL_STORAGE_FAILED` | 1 | Skill 目录不可写；让目录可写，或只由宿主注入环境变量 |
| `AUTH_FAILED` | 3 | Token 无效或账号未绑定阿里云/未实名；让用户检查后重新配置，不要循环重试 |
| `INVALID_ARGUMENT` / `REFERENCE_*` / `UNSUPPORTED_REFERENCE` | 2 | 修正参数或本地参考图；请求未提交 |
| `OUTPUT_EXISTS` | 2 | 换 `--out`，或用户同意后加 `--overwrite`；请求未提交 |
| `INSUFFICIENT_BALANCE` / `RATE_LIMITED` | 8 | 停止并告知用户余额或限流，不并发重试 |
| `REQUEST_REJECTED` | 4 | 查看 `error.details.response`；不要原样重发 |
| `TASK_FAILED` | 6 | 向用户报告 `details.response`；不要悄悄重新生成 |
| `TASK_TIMEOUT` | 7 | 用同一个 `task_id` 执行 `wait`，不要重新 `generate/edit` |
| `NETWORK_ERROR` / `NETWORK_TIMEOUT` / `SERVER_ERROR` | 5 | POST 可能已被受理；先核对任务，不要自动重新提交 |
| `DOWNLOAD_FAILED` / `INVALID_RESPONSE` | 5 | 任务可能已经完成并计费；用原 `task_id` 执行 `wait` 取结果，不要重提 |
| `OUTPUT_WRITE_FAILED` | 5 | 换可写路径；不要重新生成 |
| `CREDENTIAL_CLEAR_FAILED` | 1 | 删除 Skill 目录内的 `.env` 失败；查看 `details.file` 并修正权限 |
| `INTERRUPTED` | 130 | 若已提交，先核对任务状态再决定是否操作 |

`retryable: true` 表示错误本身可能是暂时的；不表示可以重新发送付费 POST。轮询和图片下载已自动重试。
