# modelscope-h3-image

供 Agent 使用的 ModelScope 图片生成 Skill，调用托管的 `MiniMax/MiniMax-H3-Image`，支持文生图和单张本地参考图编辑。

版本 `0.6.0`，支持 macOS、Linux、Windows 和 Python 3.9+，只依赖标准库。

## 安装

把仓库克隆或复制到 Agent 的 skills 目录即可，不需要构建或解压。Agent 先读 [SKILL.md](SKILL.md)。

## 使用

```bash
python3 scripts/ms_image.py auth status
python3 scripts/ms_image.py auth set

python3 scripts/ms_image.py generate \
  --prompt "一只金渐层猫坐在木桌上，柔和窗光，照片级真实感" \
  --size 1536x1024 --seed 42 --out ./cat.png
```

Windows 使用 `py -3` 或 `python`。完整参数和参考图编辑示例见 [SKILL.md](SKILL.md)。

Token 优先从宿主环境变量读取。没有时自动打开本地终端窗口供用户隐藏输入，保存到 Skill 目录内的 `.env`（已被 Git 忽略），下次继续使用。卸载时删除整个 Skill 目录即可一并清除 Token，不在系统其他位置留文件。详见 [references/credentials.md](references/credentials.md)。

`auth status` 查看状态，`auth clear` 只删除 Skill 内的 `.env`。

## 目录

```text
SKILL.md                      Agent 使用说明
scripts/ms_image.py           CLI
references/credentials.md     Token 来源、窗口输入与清理
references/errors.md          错误码与处理
```
