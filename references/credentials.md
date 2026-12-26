# Token 与清理

Token 只来自两个位置，按顺序取第一个：

1. 当前进程环境变量：`MODELSCOPE_API_TOKEN`，兼容 `MODELSCOPE_API_KEY`、`MODELSCOPE_TOKEN`
2. Skill 根目录的 `.env`：`<skill>/.env`

不会读取或写入 `~/.config`、Application Support、系统钥匙串或其他目录。宿主、CI 可只使用环境变量。

`auth status` 只检查是否配置，不验证 Token 是否有效（不发起网络请求）。`auth status --check` 在未配置时退出码 3，便于脚本/CI 做前置检查；`ok:true, configured:false` 仍然表示“这条查询命令跑成功了”。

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

删除整个 Skill 目录即可同时删除脚本、文档和 `.env`。除 `.env` 外没有持久状态文件。

登录窗口会在系统临时目录创建一次性的启动脚本/状态文件（形如 `ms-image-login-*`）：macOS 窗口正常结束后会清理；若等待 300 秒仍无结果，会**保留**该临时启动器以便用户继续完成输入（不含 Token）。Linux 还在等结果时同样会保留，直到结果写入或由下次清理。它们是系统临时文件，不是持久凭据；Token 仍只写入 `.env`。

无桌面、CI 环境或 `MODELSCOPE_IMAGE_NO_PROMPT=1` 时不弹窗，返回 `AUTH_MISSING`。窗口默认等待 300 秒。

## 高级：API 根地址

`MODELSCOPE_API_BASE` 只用于测试 / 企业网关，默认 `https://api-inference.modelscope.cn/`。脚本拒绝非 HTTPS，除非目标是 `127.0.0.1` / `localhost` / `::1`（本地测试）；非法值返回 `INVALID_API_BASE`（退出码 2），不会发出任何请求或提示输入 Token。**不要把它指向不受信任的地址**：请求会带 `Authorization: Bearer <token>`。
