---
name: wps365
description: 以 WPS 365 企业账号操作云文档、智能文档（airpage）、智能表格（airsheet）、多维表（dbsheet）、日历日程、在线会议、邮箱、通讯录和群聊。用户提到 WPS 365、企业 WPS、365.kdocs.cn 链接，或要在企业 WPS 中查找文件、写文档、改表格、约会议、读纪要、查邮件时使用。个人 WPS 账号的金山文档使用「金山文档」连接器。
---

# WPS 365

## 调用方式

1. 用 `search_commands` 按命令名（如 `drive.file.search`）、片段（如 `calendar.event`）或中文关键词查询，读取返回的 `description`、`input_schema`、`examples` 和 `dispatcher`。
2. 用返回的 `dispatcher` 调用，参数为 `{"name": "命令名", "arguments": {...}}`；不得改用低风险入口。
3. 命令说明沿用官方 CLI 写法：`--xxx-yy` 对应参数 `xxx_yy`；名称以 `_body` 结尾的参数和 `airpage.import.create` 的 `content` 都传 JSON 字符串。

所有命令以当前授权用户身份执行。发送新的 IM 消息、建群、改群、查看群消息记录、列出全体用户、按 ID 查询指定用户及其部门和移除参会人只支持应用身份，本连接器不提供；只能回复已有消息（`im.chat-message.reply`）。命令说明中提到的通用 `api` 命令同样不提供，只能使用目录中的命令。

## 使用规则

- 定位文件：先用 `drive.file.search` 或最近、收藏、常用文件列表拿到 `drive_id` 和 `file_id`；目录根的 `parent_id` 为 `0`。
- 分页一律跟随响应中的 `next_page_token` 传入 `page_token`；通讯录的 `total` 受可见范围影响，不能用来判断是否翻完。
- 日程时间使用带时区的 RFC3339 格式，例如 `2026-09-01T14:00:00+08:00`。
- `airsheet.data.update` 的 `range_data_body` 每项必须包含 `op_type`、`row_from`、`row_to`、`col_from`、`col_to`；命令示例中的 `row`、`col` 会被服务端忽略并写到 A1，不要照抄。
- `airpage.block.create` / `airpage.block.update` 写入的是纯文本段落，不解析 Markdown。
- 写入后用对应的查询命令回读确认结果；创建文件后向用户展示可访问链接。

## 错误处理

| 错误 | 处理 |
|------|------|
| `403000001` / `ErrPrivileges`（如 `interface_company_doc`） | 企业套餐不含该能力，需企业管理员开通商业高级版或商业旗舰版；与授权权限无关，重新授权无效 |
| 权限未开通、`invalid_scope` | 企业自建应用未开通对应权限，请管理员开通并审批后重新授权 |
| 无权访问某文件或资源 | 告知用户联系资源所有者；不要换参数或换命令绕过 |
