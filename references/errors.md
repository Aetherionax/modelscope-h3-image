# 错误处理

失败时 stdout 为 `{"schema_version":1,"ok":false,"error":{"code","message","retryable","hint"?,"details"?}}`，退出码非零。意外异常也会收敛为 `INTERNAL_ERROR` JSON（退出码 1）；`--help` / `--version` 是文本输出。

| `error.code` | 退出码 | Agent 动作 |
|---|---:|---|
| `AUTH_MISSING` / `AUTH_INVALID_FORMAT` | 3 | 已尝试本地窗口但未完成，或环境无法弹窗；让用户运行 `auth set`，或由宿主注入环境变量 |
| `CREDENTIAL_STORAGE_FAILED` | 1 | Skill 目录不可写；让目录可写，或只由宿主注入环境变量 |
| `AUTH_FAILED` | 3 | Token 无效或账号未绑定阿里云/未实名；让用户检查后重新配置，不要循环重试 |
| `INVALID_API_BASE` | 2 | `MODELSCOPE_API_BASE` 必须是 HTTPS（本机回环 HTTP 仅用于测试）；请求未发出 |
| `INVALID_ARGUMENT` / `REFERENCE_*` / `UNSUPPORTED_REFERENCE` | 2 | 修正参数或本地参考图；请求未提交 |
| `OUTPUT_EXISTS` | 2 | 换 `--out`，或用户同意后加 `--overwrite`；请求未提交 |
| `INSUFFICIENT_BALANCE` / `RATE_LIMITED` | 8 | 停止并告知用户余额或限流，不并发重试 |
| `REQUEST_REJECTED` | 4 | 查看 `error.details.response`；不要原样重发 |
| `TASK_FAILED` | 6 | 任务终态失败（`FAILED` / `CANCELED` / `CANCELLED` / `EXPIRED` / `ABORTED` / `TIMED_OUT`）；报告 `details.task_status` 与 `response`，不要悄悄重新生成 |
| `TASK_TIMEOUT` | 7 | 用同一个 `task_id` 执行 `wait`，不要重新 `generate/edit` |
| `NETWORK_ERROR` / `NETWORK_TIMEOUT` / `SERVER_ERROR` / `HTTP_ERROR` | 5 | POST 可能已被受理；先核对任务，不要自动重新提交 |
| `DOWNLOAD_FAILED` | 5 | 下载失败、为空、或超过 64 MiB 上限；任务可能已计费。用原 `task_id` 执行 `wait` 取结果，不要重提 |
| `INVALID_RESPONSE` | 5 | 响应不是合法 JSON / 结构不符 / 下载内容不是可识别图片；任务可能已完成并计费。检查服务方返回，用原 `task_id` 重试获取，不要重提 |
| `OUTPUT_WRITE_FAILED` | 5 | 换可写路径；不要重新生成 |
| `CREDENTIAL_CLEAR_FAILED` | 1 | 删除 Skill 目录内的 `.env` 失败；查看 `details.file` 并修正权限 |
| `INTERNAL_ERROR` | 1 | 未预期的内部异常；保留 `message` 反馈，检查任务状态，不要立即重提 |
| `INTERRUPTED` | 130 | 若已提交，先核对任务状态再决定是否操作 |

## 关于 `retryable`

`retryable: true` 表示**这个动作可以安全地再试一次**；代码只会自动重试轮询 GET 与图片下载（次数有限），从不自动重发付费 POST。

`NETWORK_TIMEOUT` 的 `retryable` 特意是 `false`：超时本身可能是暂时的，但提交请求可能已经被受理，正确动作是用 `task_id` 执行 `wait`。`TASK_TIMEOUT` 的 `retryable: true` 指的是继续等待同一任务，不是重新生成。轮询自动重试达到上限后，`details.task_id` 仍可用于 `wait`。

下载内容若是 HTML/JSON 而不是图片、或体积超限，分别得到 `INVALID_RESPONSE` 或 `DOWNLOAD_FAILED`；此时不会写出目标文件。
