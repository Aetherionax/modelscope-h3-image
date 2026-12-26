---
name: modelscope-h3-image
description: 通过魔搭 ModelScope API-Inference 调用 MiniMax-H3-Image 文生图，或用一张本地参考图编辑图片。用户要求用魔搭/ModelScope、MiniMax H3 生成图片，或按原图加删改元素时使用。
metadata:
  version: "0.7.1"
  license: MIT
---

# ModelScope H3 生图与改图

调用魔搭托管的 `MiniMax/MiniMax-H3-Image`。支持 macOS、Linux、Windows 和 Python 3.9+，不需要安装第三方包或模型。

**一次调用只提交一次；`ok:true` 只代表拿到了合法图片，不代表符合提示词——生图后必须看图验收。**

## 按任务选命令

- 文字生成图片：`generate`
- 用一张本地原图编辑：`edit --reference`
- 查看已提交任务：`wait --task-id`

下面的示例用 `python3`；Windows 换成 `py -3` 或 `python`。

## Token

`generate`、`edit`、`wait` 会自动查找 Token。没有时自动打开本地终端窗口，让用户隐藏输入；保存到本 Skill 目录内的 `.env` 后继续原命令。卸载时删除整个 Skill 目录即可，不在其他持久位置留文件。Agent 不要向用户索取 Token，也不要读取或打印 `.env`。

也可以先运行 `auth status`（只检查，不开窗口）；需要供给 CI/脚本做前置检查时用 `auth status --check`（未配置时退出码 3）。手动配置用 `auth set`，清除用 `auth clear`。Token 优先来自环境变量 `MODELSCOPE_API_TOKEN`（兼容 `MODELSCOPE_API_KEY`、`MODELSCOPE_TOKEN`），否则读取 Skill 目录内的 `.env`。见 [references/credentials.md](references/credentials.md)。

## 文生图

```bash
python3 <skill>/scripts/ms_image.py generate \
  --prompt "一只金渐层猫坐在木桌上，柔和窗光，照片级真实感" \
  --size 1536x1024 --seed 42 --out "/absolute/path/cat.png"
```

- `--prompt` / `--prompt-file PATH`：必填，二选一。写清主体、场景、光线和风格；长提示用 `--prompt-file`（UTF-8 文本）。
- `--out`：输出文件；除 `--no-wait` 外必填。默认不覆盖，确认后才加 `--overwrite`。
- `--size WIDTHxHEIGHT`：可选，已验证 `1024x1024`、`1536x1024`、`2048x1536`；`generate` 省略时默认返回 760×1280 竖图。代码接受每边 64–2048 的整数，但其他尺寸可能被服务端拒绝。
- `--seed`：可选，整数。相同提示词、尺寸、seed 与模型版本下有助于复现；不保证跨模型版本逐像素相同。
- `--timeout`：可选，等待秒数，默认 600。

## 参考图编辑

```bash
python3 <skill>/scripts/ms_image.py edit \
  --prompt "Edit <Picture 1>. Add a small red bow tie around the cat's neck. Keep the cat, pose, background and lighting unchanged." \
  --reference "/absolute/path/source.png" \
  --seed 42 --out "/absolute/path/edited.png"
```

- `--reference`：必填，只支持一张本地图片（PNG、JPEG、WebP 或 GIF，最大 5 MiB）。
- 提示词用 `<Picture 1>` 指代原图，并说明要改什么、保留什么。
- **尺寸**：`edit` 省略 `--size` 时会把请求尺寸设为参考图的宽高（参考图每边须在 64–2048 内；否则用服务默认并提示）。真实调用验证：不显式设置尺寸时服务会返回默认的 760×1280，所以务必让默认值生效或自己传 `--size`。
- 编辑不是局部重绘（不是 mask/inpaint）：构图、背景细节可能与原图不同，不保证逐像素保留。以实际下载的 JSON 尺寸为准，并按下面「生成后验收」检查保留项。

## 长任务与重试

```bash
# 只提交，返回 task_id
python3 <skill>/scripts/ms_image.py generate --prompt "..." --no-wait
# 用原 task_id 等待并下载，不重新提交
python3 <skill>/scripts/ms_image.py wait --task-id "<task_id>" --out "/absolute/path/out.png"
```

一次生成调用只提交一次 POST；提交成功后 stderr 会立刻出现 `task_id=...`。超时或失败后**不要重新运行 `generate/edit`**；用 `task_id` 运行 `wait`。下载网络错误和轮询瞬时错误会自动有限重试，不会重复提交。若没有保存 `task_id`，先向用户要它，不要猜。

## 生成后验收（必须）

1. 用宿主可用的读图工具打开 `image.path`，实际核对：主体、要改的元素、必须保留的属性。`ok:true` 只证明下载到了合法图片。
2. 向用户报告：绝对路径、格式、宽高、字节数、sha256（至少前 12 位），以及你实际看到了什么。没有看图就不要说“符合要求”。
3. 不符合时：说明差在哪里，提议改提示词 / 换 seed；**不要自动重新提交付费任务**，先征得用户同意。
4. 下载内容非法（`INVALID_RESPONSE`）、写入失败或超时时，不要宣称已生成。有 `task_id` 时用 `wait`；没有时先核对任务状态再决定。

## 输出

stdout 是一份 JSON；连未预期的内部异常也会返回 `{"ok":false,"error":{"code":"INTERNAL_ERROR",...}}`。进度在 stderr。`--help` / `--version` 是文本例外。成功示例：

```json
{
  "schema_version": 1,
  "ok": true,
  "operation": "generate",
  "task_id": "abc",
  "status": "SUCCEED",
  "model": "MiniMax/MiniMax-H3-Image",
  "prompt_sha256": "...",
  "image": {
    "path": "/absolute/path/cat.png",
    "format": "png",
    "width": 1536,
    "height": 1024,
    "bytes": 2345112,
    "sha256": "..."
  },
  "elapsed_seconds": 17.4
}
```

若实际返回格式与 `--out` 的图片扩展名不一致，`image` 会带 `"extension_mismatch": true`，stderr 有警告；以实际 `format` 为准。失败时 `ok` 为 `false`，退出码非零。处理方式见 [references/errors.md](references/errors.md)。

## 不适用范围

- 不支持多张参考图、mask / inpaint、批量队列、视频生成或本地模型推理。
- 不保证精确文字排版、中文字形、人物身份或版权合规；这些需要人工审查。
- 不自动重试付费 POST，不替你决定是否承担再次生成的费用。见 [POSITIONING.md](POSITIONING.md)。
