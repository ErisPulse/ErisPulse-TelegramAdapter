# 更新日志

所有版本更新遵循 [语义化版本控制](https://semver.org/lang/zh-CN/) 规范。

> **如何阅读本日志**
> 每个版本分为 "新增"/"变更"/"修复"/"移除"/"废弃" 等部分。建议开发者在升级前先阅读对应版本的 Breaking Change 和修复内容。

> **贡献日志**
> 如需为新版本添加日志，请在对应版本号下补充内容，并注明日期和主要贡献者。

---

## 规则

### 必须包含的信息
1. **贡献者信息**：每项变更必须标明贡献者，格式为 `@Github用户名`
2. **变更类型**：明确标识变更类型（新增/变更/修复/移除/废弃等）
3. **日期信息**：版本发布日期采用 `YYYY/MM/DD` 格式

### 示例格式

```markdown
## [version] - 2025/08/20
> 开发版本

### 新增

- By [贡献者](https://github.com/贡献者)
  - `模块名` 模块新增功能描述：
    - 具体功能点1
    - 具体功能点2
```

---

## [4.3.9] - 2026-12-11

### 新增

- 声明 `min_sdk_version = "2.7.1"`：ErisPulse 低于该版本时加载期报错并跳过本适配器。

## [4.3.8] - 2026/12/11

### 修复

- 异常路径不再静默吞掉：回复目标非整数、getMe 失败、关闭清理、i18n 注册与框架版本检测失败均按级别留痕（软降级/清理 debug 带 bot 上下文），发送与轮询行为不变；消息登记表容量与媒体上传超时参数集中为模块常量。

## [4.3.7] - 2026/12/11

### 修复

- 协议健壮性：Bot API 遇 HTTP 429 按 `parameters.retry_after`/`Retry-After` 退避重试（最多 3 次、单次等待封顶 60s）；轮询 offset 在分发前推进到批内最大 `update_id+1`（分发失败仅留痕不重发，缺失有效 `update_id` 的更新跳过不再 KeyError）；纯文本超过 4096 字符按上限分片发送（修饰仅作用首片、mention 实体按片切分，富文本不分片）。

## [4.3.6] - 2026/12/11

### 修复

- 日志与错误信息脱敏：API 请求/响应 debug 日志、下载/轮询/发送失败信息中的 bot token 一律掩码为 `***`（保留端点名等非敏感部分），不再整条打印含 token 的 URL。

## [4.3.5] - 2026/12/11

### 变更

- `get_file` 经 `getFile` 解析 `file_path`：`type=url` 返回下载地址，`type=data` 下载字节；Bot API 无独立上传端点，`upload_file` 与分片动作仍返回 `10002`。

## [4.3.4] - 2026/12/11

### 变更

- `call_api` 对 `upload_file` / `get_file` 及分片传输动作返回 `retcode=10002`（Bot API 无独立文件资源登记与分片接口，文件经 multipart 发送方法传输）；Bot API 真实失败仍透传 `34100` 并保留 `telegram_raw`。

## [4.1.0] - 2026/07/08

### 修复

- 修复 `TelegramAccountConfig` 未声明 `bot_id` 字段导致启动报错 `'TelegramAccountConfig' object has no attribute 'bot_id'` 的问题
  - `bot_id` 不再写入配置 dataclass，改为运行时从 `getMe` 响应中获取并存储于 `_bot_ids` 字典
  - `emit_meta`（connect/disconnect）与日志输出改用 `_get_bot_id()` / `_bot_id_display()` 辅助方法

### 变更

- 配置字段 metadata 迁移至新格式：`description` 支持 i18n（`{"i18n": ..., "default": ...}`），`webui` 键更名 `ui`
- 新增 `_schema_meta.group_labels` 分组显示名（Dashboard 分区标题）
- 启动时通过 `register_config_i18n` 注册中英文翻译
- **全面国际化**：所有日志/错误消息通过 `i18n.t()` 输出，注册 zh-CN/en 双语翻译

## [3.5.0] - 2026/02/12

### 新增

- By @wsu2059q
  - **消息发送功能增强**
    - 媒体发送方法（Image、Video、Voice、Audio、File）现在支持 URL 和 bytes 两种输入方式
    - 新增链式修饰方法：`At(user_id)`、`AtAll()`、`Reply(message_id)`
    - 实现大小写不敏感的方法名调用，通过映射表自动转换
    - 新增 `Raw_ob12` 方法，支持 OneBot12 标准格式的组合消息发送
    - 新增 `Raw_json` 方法，支持原始 JSON 格式消息发送
    - 调用不支持的发送方法时会自动发送文本提示

- By @wsu2059q
  - **Raw_ob12 消息解析逻辑重构**
    - 支持复杂组合消息（文本 + @用户 + 回复 + 媒体）
    - 支持 OneBot12 标准的 `mention` 和 `reply` 消息段类型
    - 自动将文本内容作为媒体消息的 caption
    - 消息段中的 `reply` 优先级高于链式修饰符 `Reply()`
    - 支持用户 ID 和用户名两种 @ 方式（自动生成 `text_mention` 或 `mention` 实体）

### 变更

- By @wsu2059q
  - **运行模式变更**
    - 移除 Webhook 模式支持，仅保留 Polling（轮询）模式
    - 检测到旧版 Webhook 配置时会发出错误日志并自动切换到 Polling 模式

- By @wsu2059q
  - **配置项简化**
    - 移除 `mode` 配置项（不再支持）
    - 移除 `webhook` 相关配置项（不再支持）
    - 保留 `token`、`proxy_enabled` 和 `proxy` 配置项

### 修复

- By @wsu2059q
  - 修复 `parse_mode=None` 参数导致 Telegram API 调用失败的问题
  - 修复回复消息 ID 未转换为整数类型的问题
  - 修复组合消息中文本内容被忽略的问题
  - 修复 @ 用户 ID 时无法生成可点击链接的问题

## [3.4.0] - 2025/08/21

### 变更
- 向 `convert` 模块添加 `telegram_raw_type` 字段
- 删除提交原始数据的接口（交由ErisPulse处理原生事件分发）
