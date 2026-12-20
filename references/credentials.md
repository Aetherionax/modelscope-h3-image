# Token 与清理

Token 只来自两个位置，按顺序取第一个：

1. 当前进程环境变量：`MODELSCOPE_API_TOKEN`，兼容 `MODELSCOPE_API_KEY`、`MODELSCOPE_TOKEN`
2. Skill 根目录的 `.env`：`<skill>/.env`

不会读取或写入 `~/.config`、Application Support、系统钥匙串或其他目录。宿主、CI 可只使用环境变量。

## 自动输入

`generate`、`edit`、`wait` 缺少 Token 时：

- 从终端运行时，在当前终端隐藏输入；
- Agent 通过管道运行时，启动 macOS Terminal、Windows 控制台或 Linux 桌面终端，在独立窗口隐藏输入。

输入后写入 Skill 根目录的 `.env`，仅包含：

```dotenv
MODELSCOPE_API_TOKEN=...
```

随后父进程读取它并继续原命令。Token 不出现在对话、命令参数或 stdout。`.env` 是明文，POSIX 权限 `0600`，并已被 `.gitignore` 忽略；Windows 依赖当前用户目录权限。同一系统用户下的程序仍可能读取它。

`auth status` 只检查，不弹窗。`auth set` 手动隐藏输入，`auth clear` 删除 `.env`；父进程环境变量仍由宿主管理。

## 卸载与禁用弹窗

删除整个 Skill 目录即可同时删除脚本、文档和 `.env`。没有额外状态文件；窗口运行时的临时启动器会自动清理。

无桌面、CI 环境或 `MODELSCOPE_IMAGE_NO_PROMPT=1` 时不弹窗，返回 `AUTH_MISSING`。窗口默认等待 300 秒。
