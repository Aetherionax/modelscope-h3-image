# modelscope-h3-image

供 Agent 使用的 ModelScope 图片生成 Skill：调用托管的 `MiniMax/MiniMax-H3-Image`，支持文生图和单张本地参考图编辑。

版本 `0.7.1` · 支持 macOS、Linux、Windows · Python 3.9+ · 仅依赖标准库。

**北极星：一次提交、结果可验证、失败可恢复——绝不让一次失败变成两次扣费。**
定位、五条原则与非目标见 [POSITIONING.md](POSITIONING.md)。

## 安装

把仓库克隆或复制到 Agent 的 skills 目录即可，不需要构建或解压。Agent 先读 [SKILL.md](SKILL.md)。

```bash
git clone https://github.com/Aetherionax/modelscope-h3-image.git <你的 skills 目录>/modelscope-h3-image
```

不同宿主的 skills 目录约定不同；把本仓库放在名为 `modelscope-h3-image` 的目录里即可。

## 使用

```bash
python3 scripts/ms_image.py auth status
python3 scripts/ms_image.py auth set

python3 scripts/ms_image.py generate \
  --prompt "一只金渐层猫坐在木桌上，柔和窗光，照片级真实感" \
  --size 1536x1024 --seed 42 --out ./cat.png
```

- 长提示词可以用 `--prompt-file prompt.txt`（UTF-8），与 `--prompt` 二选一。
- 参考图编辑用 `edit --reference 原图.png --prompt "Edit <Picture 1>. …"`；只支持一张，PNG/JPEG/WebP/GIF，≤ 5 MiB。省略 `--size` 时默认采用参考图宽高（64–2048 内）；编辑不是局部重绘，构图/背景细节可能变化。
- 超时或断线后**不要重跑 generate**：用 `--no-wait` 或错误里的 `task_id` 执行 `wait --task-id ... --out ...`。
- Windows 把 `python3` 换成 `py -3` 或 `python`。完整参数见 [SKILL.md](SKILL.md)。

### 生图之后先看图

`ok:true` 只证明拿到了合法图片，**不证明符合提示词**。Agent 必须用可用的读图工具打开
`image.path` 核对主体、改动与保留项，再向用户报告绝对路径、格式、宽高与 sha256。
不符合时先说明差在哪里、提议改 prompt / seed；不要自动重复提交付费任务。

## Token

Token 优先从宿主环境变量读取（`MODELSCOPE_API_TOKEN`，兼容 `MODELSCOPE_API_KEY`、`MODELSCOPE_TOKEN`）。
没有时自动打开本地终端窗口供用户隐藏输入，保存到 Skill 目录内的 `.env`（已被 Git 忽略），下次继续使用。
卸载时删除整个 Skill 目录即可一并清除 Token，不在其他持久位置留文件。详见 [references/credentials.md](references/credentials.md)。

`auth status` 查看状态（不联网）；`auth status --check` 在未配置时退出码 3；`auth clear` 只删除 Skill 内的 `.env`。

## 输出与错误

stdout 始终是一份 JSON（正常结果、业务错误、未预期的内部异常都会返回 JSON 错误对象；`--help` / `--version` 是文本例外）。成功示例：

```json
{
  "schema_version": 1,
  "ok": true,
  "operation": "generate",
  "task_id": "abc",
  "status": "SUCCEED",
  "model": "MiniMax/MiniMax-H3-Image",
  "prompt_sha256": "…",
  "image": {
    "path": "/absolute/path/cat.png",
    "format": "png",
    "width": 1536,
    "height": 1024,
    "bytes": 2345112,
    "sha256": "…"
  },
  "elapsed_seconds": 17.4
}
```

失败时 `ok:false`、退出码非零。错误码、退出码与 `retryable` 的准确含义见 [references/errors.md](references/errors.md)。

几条硬约束：

- 一次 `generate/edit` 只发一次 POST；轮询 GET 与下载才有自动有限重试，且有次数上限。
- 下载的字节必须通过 magic bytes 检查（PNG / JPEG / WebP / GIF）才会原子写入；拒绝 HTML 错误页与超过 64 MiB 的内容。
- 已有输出默认不覆盖；`--overwrite` 才会替换，写入用 `mkstemp` + `fsync` + `os.replace`。
- `MODELSCOPE_API_BASE` 仅允许 HTTPS（`127.0.0.1` / `localhost` 的 HTTP 仅用于本地测试）；违法配置直接 `INVALID_API_BASE`，不会把 Bearer Token 发出去。
- Token 不接命令行、不写日志、不进 stdout；错误响应预览会脱敏。

## 开发与测试

测试全部离线：本地回环 mock API 驱动真实 CLI 子进程，不访问 ModelScope、不消耗额度。

```bash
python3 -m unittest discover -s tests -v
```

覆盖：成功输出契约、字段别名与 `wait` 续查不重提、终态失败快速返回、HTML 当图片被拒、401 映射、
输出覆盖策略、超时后 `wait` 单次提交、`--prompt-file`、坏 API base / 间隔校验、无 Token 无弹窗失败、
四种格式尺寸解析、Token 优先级与 0600 权限、`auth status --check`、意外异常仍返回 JSON。

CI（`.github/workflows/tests.yml`）在 Ubuntu / macOS / Windows + Python 3.9 / 3.12 上运行同一套测试。

## 目录

```text
SKILL.md                       Agent 使用说明与验收步骤
POSITIONING.md                 定位、原则、非目标
scripts/ms_image.py            CLI（标准库）
references/credentials.md      Token 来源、窗口输入与清理
references/errors.md           错误码与处理
tests/test_ms_image.py         离线测试
.github/workflows/tests.yml    CI
CHANGELOG.md                   版本变化
LICENSE                        MIT
```

## 许可

MIT © 2026 Aetherionax。见 [LICENSE](LICENSE)。
