# Changelog

## Unreleased — 2026-12-27

- 移除 GitHub Actions CI（删除 `.github/workflows/tests.yml`）；本项目不配置 CI/CD。
  离线测试 `python3 -m unittest discover -s tests -v` 保留，可在本地运行。

## 0.7.1 — 2026-12-27

真实 API 调用发现并修复的问题。

- **edit 省略 `--size` 会丢失参考图尺寸**：用 1024×1024 的参考图真实调用 `edit` 时，服务返回了
  默认的 760×1280；0.7.0 文档却写“输出原图尺寸的 PNG”。现在 `edit` 未显式传 `--size` 时会把
  请求尺寸设为参考图的宽高（参考图每边须在 64–2048 内，否则提示并用服务默认）；显式 `--size` 仍优先。
- 文档如实说明：编辑不是 mask/inpaint，构图与背景细节可能与原图不同，不承诺逐像素保留。
- 测试隔离：CLI 测试改为在临时 Skill 根目录运行脚本副本，即使仓库里有真实 `.env` 也不会读到，
  也不会把真实 Token 发给本地 mock。测试 16 → 17 条（新增 edit 默认尺寸与显式覆盖）。
- README / README_EN 版本同步。

### 0.7.0 真实调用记录（本机，2026-12-27）

- `generate`（提示词：橘色小猫/浅蓝圆垫/卡通插画，`1024x1024`，seed 42）：成功，耗时 16.849 s，
  task_id `34838c05-71a9-479e-a9a6-1d780d36511a`，PNG 1024×1024 / 1,023,911 bytes；看图符合描述。
- `edit`（同一图加红色小领结，seed 42，未指定 size）：成功，耗时 22.889 s，task_id
  `9807f5e2-956b-484d-9f99-218d13f578df`，PNG **760×1280** / 1,128,061 bytes；领结已添加，
  猫仍坐在圆垫上，但画幅从方形变成竖图。该次调用促成了 0.7.1 的修复。
- 0.7.1 复测 `edit`（同 prompt / seed / 参考图，仍不传 `--size`）：stderr 提示使用参考图尺寸
  1024x1024，成功，耗时 22.775 s，task_id `af6d1754-8a33-41fc-9df3-ce41ef98e096`，
  PNG 1024×1024 / 1,157,808 bytes。领结已添加，猫/姿势/窗与圆垫构图保留；但背景可见颗粒/杂色
  纹理，与原图并不逐像素一致——再次说明该 model 的编辑不是无痕局部重绘。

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
- `auth status --check`：未配置时 `AUTH_MISSING` 退出码 3，方便脚本/自动化前置检查。
- 离线测试 `tests/test_ms_image.py`（16 条，mock 本地 API，覆盖成功/失败/恢复/凭据/JSON 兜底）。
- `POSITIONING.md`（北极星、五条原则、非目标）、`CHANGELOG.md`、`CONTRIBUTING.md`、`README_EN.md`、MIT `LICENSE`。
- SKILL 增加「生成后验收（必须）」：Agent 必须打开图片核对后再报告；文档明确不适用范围。

### Docs
- `references/credentials.md`：修正“不留文件”为准确描述（系统临时登录启动器在超时/等待时可能保留，不含 Token）；补充 `--check` 与 `MODELSCOPE_API_BASE`。
- `references/errors.md`：`retryable` 明确定义为“该动作可安全再试”；`NETWORK_TIMEOUT` 的 false 是防重复扣费设计；新增错误码与终态说明。
- README 重写并给出离线测试方法。
