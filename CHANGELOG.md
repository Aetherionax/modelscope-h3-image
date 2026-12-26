# Changelog

## 0.7.0 — 2026-12-27

根据审阅（`modelscope-h3-image-review.md`）修复契约缺口，并补上可重复验证的测试与边界文档。

### Fixed / 契约
- **stdout JSON 兜底**：`main()` 增加 catch-all，未预期异常输出
  `{"schema_version":1,"ok":false,"error":{"code":"INTERNAL_ERROR",...}}`（退出码 1）；
  traceback 仅在 `MODELSCOPE_IMAGE_DEBUG=1` 时写 stderr，并经过已知 Token 脱敏。
- **下载校验**：图片字节必须匹配 PNG / JPEG / WebP / GIF magic bytes，否则 `INVALID_RESPONSE` 且不落盘；
  下载超过 64 MiB 拒绝；API JSON 响应超过 4 MiB 拒绝。
- **尺寸解析**：补齐 JPEG SOF 与 WebP（VP8 / VP8L / VP8X）宽高，不再返回 null。
- **扩展名提示**：实际返回格式与 `--out` 扩展名不一致时，stderr 警告并在 `image` 中给出 `extension_mismatch: true`。
- **task 字段与终态**：`task_status` 兼容 `TaskStatus` 且大小写归一；`FAILED / CANCELED / CANCELLED / EXPIRED / ABORTED / TIMED_OUT` 立即失败（`TASK_FAILED`，不再等满 timeout）。
- **MODELSCOPE_API_BASE 校验**：只允许 HTTPS；仅 `127.0.0.1` / `localhost` / `::1` 允许 HTTP（测试）；非法值在任何网络/Token 提示前返回 `INVALID_API_BASE`（exit 2）。
- 提交成功后在 stderr 立即打印 `task_id=...`，进程即使随后被杀也能用 `wait` 续查。
- `--interval` 最小值 0.2 秒，避免忙等；`408` / `425` 加入瞬时状态集合。
- 成功 JSON 增加 `schema_version`、`model`、`prompt_sha256`。

### Added
- `--prompt-file PATH`（UTF-8，与 `--prompt` 二选一），适合长提示与 Windows 命令行长度限制。
- `auth status --check`：未配置时 `AUTH_MISSING` 退出码 3，方便 CI/脚本前置检查。
- 离线测试 `tests/test_ms_image.py`（16 条，mock 本地 API，覆盖成功/失败/恢复/凭据/JSON 兜底）。
- CI（`.github/workflows/tests.yml`）：Ubuntu / macOS / Windows × Python 3.9 / 3.12。
- `POSITIONING.md`（北极星、五条原则、非目标）、`CHANGELOG.md`、`CONTRIBUTING.md`、`README_EN.md`、MIT `LICENSE`。
- SKILL 增加「生成后验收（必须）」：Agent 必须打开图片核对后再报告；文档明确不适用范围。

### Docs
- `references/credentials.md`：修正“不留文件”为准确描述（系统临时登录启动器在超时/等待时可能保留，不含 Token）；补充 `--check` 与 `MODELSCOPE_API_BASE`。
- `references/errors.md`：`retryable` 明确定义为“该动作可安全再试”；`NETWORK_TIMEOUT` 的 false 是防重复扣费设计；新增错误码与终态说明。
- README 重写并给出离线测试方法。
