---
name: modelscope-h3-image
description: 通过魔搭 ModelScope API-Inference 调用 MiniMax-H3-Image 文生图，或用一张本地参考图编辑图片。用户要求用魔搭/ModelScope、MiniMax H3 生成图片，或按原图加删改元素时使用。
---

# ModelScope H3 生图与改图

调用魔搭托管的 `MiniMax/MiniMax-H3-Image`。支持 macOS、Linux、Windows 和 Python 3.9+，不需要安装第三方包或模型。

## 按任务选命令

- 文字生成图片：`generate`
- 用一张本地原图编辑：`edit --reference`
- 查看已提交任务：`wait --task-id`

下面的示例用 `python3`；Windows 换成 `py -3` 或 `python`。

## Token

`generate`、`edit`、`wait` 会自动查找 Token。没有时自动打开本地终端窗口，让用户隐藏输入；保存到本 Skill 目录内的 `.env` 后继续原命令。卸载时删除整个 Skill 目录即可，不会在系统其他位置留下文件。Agent 不要向用户索取 Token，也不要读取或打印 `.env`。

也可以先运行 `auth status`（只检查，不开窗口）；手动配置用 `auth set`，清除用 `auth clear`。Token 优先来自环境变量 `MODELSCOPE_API_TOKEN`，否则读取 Skill 目录内的 `.env`。见 [references/credentials.md](references/credentials.md)。

## 文生图

```bash
python3 <skill>/scripts/ms_image.py generate \
  --prompt "一只金渐层猫坐在木桌上，柔和窗光，照片级真实感" \
  --size 1536x1024 --seed 42 --out "/absolute/path/cat.png"
```

- `--prompt`：必填。写清主体、场景、光线和风格。
- `--out`：输出文件；除 `--no-wait` 外必填。默认不覆盖，确认后才加 `--overwrite`。
- `--size WIDTHxHEIGHT`：可选，已验证 `1024x1024`、`1536x1024`、`2048x1536`；省略时默认返回 760×1280 竖图。
- `--seed`：可选，整数。相同提示词、尺寸和 seed 可复现同一张图；换 seed 生成不同构图。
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
- 已验证单张本地图片编辑，输出原图尺寸的 PNG。

## 长任务与重试

```bash
# 只提交，返回 task_id
python3 <skill>/scripts/ms_image.py generate --prompt "..." --no-wait
# 用原 task_id 等待并下载，不重新提交
python3 <skill>/scripts/ms_image.py wait --task-id "<task_id>" --out "/absolute/path/out.png"
```

一次生成调用只提交一次 POST。超时后不要重新运行 `generate/edit`；用返回的 `task_id` 运行 `wait`。下载网络错误和轮询瞬时错误会自动重试，不会重复提交。

## 输出

stdout 始终是一份 JSON，进度在 stderr。成功示例：

```json
{
  "ok": true,
  "operation": "generate",
  "task_id": "abc",
  "status": "SUCCEED",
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

失败时 `ok` 为 `false`，退出码非零。处理方式见 [references/errors.md](references/errors.md)。
