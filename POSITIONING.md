# POSITIONING — modelscope-h3-image

## 一句话

让 Agent 安全调用 ModelScope 的 `MiniMax/MiniMax-H3-Image`：**一次提交、结果可验证、失败可恢复**。

## 北极星

**每一次生成/编辑调用，要么交付一张经过验证的图片，要么给出可执行的下一步；绝不让一次失败变成两次扣费。**

`深度轴` 不是“能画多少风格”，而是 **可信赖的付费调用与恢复**：
`task_id` 是凭证，`wait` 是恢复，`sha256` 是交付物，`ok:true` 不是成功。

## 五条原则

1. **Single Submission（一次提交）**：任何超时、网络错误、任务失败都不自动重发 POST。提交成功后立即输出 `task_id`；重试只发生在轮询 GET 与下载上。
2. **Verify before report（验证后交付）**：下载的字节必须是可识别的图片；Agent 必须打开图片看过，再向用户报告路径、尺寸与 sha256。
3. **Fail in JSON（失败也是契约）**：正常错误、参数错误、未预期的内部异常，stdout 都是一份 `{ok:false,error:{code,message,retryable,hint?}}`；退出码有语义；stderr 是给人看的进度。
4. **最少权限（Least privilege）**：环境变量优先；Token 不接命令行、不进日志、错误响应预检会脱敏；本地 `.env` 仅 `0600`（POSIX）；API 根地址只允许 HTTPS（本机回环 HTTP 仅测试）。
5. **边界写出来（Explicit non-goals）**：没有写进文档的能力，不假装支持。

## 非目标

- 不是通用绘图工作台：不支持多参考图、mask / inpaint、批量队列、视频、模型训练或本地推理。
- 编辑不是局部重绘：构图、背景细节与原图可以不同，不承诺逐像素保留；要求严格保留时需人工验收。
- 不保证精确文字排版、中文字形、人物身份、特定艺术风格或版权合规。
- 不保证跨模型版本逐像素复现；`seed` 仅是复现的有利条件之一。
- 不自动重试付费 POST；不替用户决定再次生成的费用。
- 不是 ModelScope 官方客户端；API 可用性、价格、配额由服务方决定。

## 适用

- 用户明确要求用 ModelScope / MiniMax H3 文生图或单张参考图编辑。
- 需要把调用交给 Agent，同时要求不重复扣费、输出可审计、失败有恢复路径。

## 不适用

- 只是要摘要/提示词 → 不要调用付费 API。
- 需要多图参考、精确局部重绘（mask）或批量高并发 → 换其他工具/自建服务。
- 无凭据、无法与用户交互、也不接受 `AUTH_MISSING` 的无头环境 → 先让宿主注入 `MODELSCOPE_API_TOKEN`。

## 新能力准入 5 问

1. 它服务于「一次提交、可验证、可恢复」中的哪一条？答不上来就不加。
2. 会新增付费 POST 吗？能否复用 `task_id` / `wait`？
3. 失败路径是否仍是 JSON、是否泄露 Token？
4. 是否需要新的持久状态或权限？如果是，卸载能带走吗？
5. 有可复现的测试或 fixture 吗？没有就先写测试。

## 证据优先级

1. **实际运行输出**（测试 / 隔离环境）> 2. 源码与测试 > 3. ModelScope 官方文档 > 4. 记忆。
不确定的写「未核实」，不要伪装成已验证。

## 相关

- [SKILL.md](SKILL.md) — Agent 的操作约定（含生图后验收）
- [references/errors.md](references/errors.md) — 错误码、退出码与 Agent 动作
- [references/credentials.md](references/credentials.md) — Token 与清理
- [CHANGELOG.md](CHANGELOG.md) — 版本变化
