# Poco 适配说明

上游版本：`wps365-open/cli v0.3.6`（提交 `945a1d6f8df5f4e54100ff9b3d8ad3eb8f87cb08`）

- 官方 Linux amd64 二进制未修改；官方命令定义文件按下载原样固定在 `provider/vendor/spec/`。
- 只收录支持用户身份的 106 条精装命令。以下 14 条只支持应用身份，不暴露：`im.message.send`、`im.message.recall`、`im.chat.get`、`im.chat.create`、`im.chat.update`、`im.chat.delete`、`im.p2p-chat.get`、`im.chat-member.list`、`im.chat-message.list`、`im.chat-message.get`、`user.list`、`user.get`、`user.dept.list`、`meeting.participant.remove`。
- 不暴露通用 `api` 命令，以及 `auth`、`config`、`spec`、`update`、`mcp` 等本地管理与常驻服务命令。
- 官方未提供可下载的 Skill 包，包内 Skill 依据官方命令说明和 CHANGELOG 编写。
- Poco Provider 负责注入用户 Token、固定命令定义、校验参数、映射风险等级和转换协议响应。
