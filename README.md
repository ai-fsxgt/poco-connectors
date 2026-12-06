# Poco 连接器

本仓库用于维护 Poco Agent 平台的可安装连接器。根目录下的每个连接器目录都是完整、独立的安装包源码，可单独开发、校验、打包、安装和发布；仓库本身不是一个需要整体构建的应用。

## 当前连接器

| 目录 | 连接器 | Key | 版本 | 主要能力 |
| --- | --- | --- | --- | --- |
| [`agent-artifacts/`](./agent-artifacts/) | Agent 产物分析 | `agent-artifacts` | `1.0.0` | 使用管理员账号按时间、用户、后缀和关键词查询与导出产物，按产物反查对话摘要与记录，提供个人及多人产出分析技能与统计脚本 |
| [`agent-usage-data/`](./agent-usage-data/) | Agent 使用数据 | `agent-usage-data` | `1.1.0` | 使用管理员账号采集运行、成本、Token、用户、部门和工作项数据，支持按类型、状态、来源和关键词筛选，提供数据读取方法与采集思路 |
| [`agent-usage-report/`](./agent-usage-report/) | Agent 使用分析 | `agent-usage-report` | `1.1.0` | 使用管理员账号读取平台使用数据，支持按类型、状态、来源和关键词筛选，按业务架构分类并生成使用分析 HTML 报告 |
| [`agentkey/`](./agentkey/) | AgentKey | `agentkey` | `1.0.1` | 网页、社交媒体、金融、电商和企业等实时数据查询 |
| [`anysearch/`](./anysearch/) | AnySearch | `anysearch` | `1.0.2` | 实时网页搜索、专业领域检索、批量搜索和网页全文提取 |
| [`baidu-netdisk/`](./baidu-netdisk/) | 百度网盘 | `baidu-netdisk` | `1.0.2` | 文件浏览与检索、文件整理、分享链接、容量查询及 URL 转存 |
| [`canva/`](./canva/) | Canva可画 | `canva` | `1.1.2` | 设计生成与编辑、素材和品牌资源、模板填充、导入导出及评论协作 |
| [`dingtalk/`](./dingtalk/) | 钉钉 | `dingtalk` | `1.0.6` | 日程、待办、文档、云盘、聊天、通讯录及业务数据操作 |
| [`dingtalk-notify/`](./dingtalk-notify/) | 钉钉消息通知 | `dingtalk-notify` | `1.2.0` | 以管理员登记的通知机器人身份按姓名、手机号或部门查找同事，发送和撤回单聊通知，并查询员工回复和已读记录 |
| [`dingtalk-robot/`](./dingtalk-robot/) | 钉钉群机器人 | `dingtalk-robot` | `1.1.3` | 通过自定义机器人 Webhook 向钉钉群发送文本或 Markdown 消息，支持 @ 成员及查看连接信息 |
| [`feishu/`](./feishu/) | 飞书 | `feishu` | `1.1.3` | 日历、任务、文档、云盘、表格、审批、聊天、邮件及业务数据操作 |
| [`github/`](./github/) | GitHub | `github` | `1.0.2` | 仓库与代码搜索、文件提交、Issue 管理、PR 评审与合并、用户及团队查询 |
| [`ima/`](./ima/) | IMA | `ima-mcp` | `1.1.1` | 笔记与知识库的搜索、读取、创建、导入及文件上传 |
| [`jianlong-oa-token/`](./jianlong-oa-token/) | 建龙 OA 凭证 | `jianlong-oa-token` | `1.1.0` | 以 IM 中发消息员工的身份换取建龙 OA 访问凭证，返回令牌、工号和有效期 |
| [`kdocs/`](./kdocs/) | 金山文档 | `kdocs` | `1.5.0` | 文档、表格、PDF、演示文稿、智能表单、云盘、知识库与表格自动化操作 |
| [`meeting-management/`](./meeting-management/) | 新钢会议管理 | `meeting-management` | `1.0.1` | 使用个人账号按日期、类别查询和全文检索会议纪要，查看督办与修改历史，按系统现有格式新增、修改、删除会议，并查询和维护重点跟踪事项 |
| [`netease-mail/`](./netease-mail/) | 网易邮箱 | `netease-mail` | `1.0.2` | 邮件收发、搜索、附件获取、文件夹查询及已读状态管理 |
| [`notion/`](./notion/) | Notion | `notion` | `1.0.2` | 工作区检索、知识沉淀、会议准备、研究文档及需求任务拆解 |
| [`qingflow/`](./qingflow/) | 轻流 | `qingflow` | `1.0.1` | 应用搭建、表单记录、审批流程、数据导入导出及图表查询 |
| [`qq-mail/`](./qq-mail/) | QQ 邮箱 | `qq-mail` | `1.1.2` | 通过 IMAP/SMTP 读取、搜索、发送邮件，获取附件并管理已读状态 |
| [`tapd/`](./tapd/) | TAPD | `tapd` | `1.0.2` | 需求、缺陷、任务、迭代、评论、工时、Wiki 与测试用例管理 |
| [`tencent-docs/`](./tencent-docs/) | 腾讯文档 | `tencent-docs` | `1.1.1` | 在线文档、表格、文件与知识库操作 |
| [`tmeet/`](./tmeet/) | 腾讯会议 | `tmeet` | `1.1.2` | 会议、录制、转写、报告、通讯录及会中控制 |
| [`wecom/`](./wecom/) | 企业微信 | `wecom` | `1.0.1` | 通讯录、消息、文档、表格、智能文档、日程、会议和待办 |
| [`weknora/`](./weknora/) | WeKnoraX 知识库 | `knowledge-base` | `1.1.1` | 检索已授权知识空间中的文档与知识，并在可写知识库中新增或更新文本 |
| [`wps365/`](./wps365/) | WPS 365 | `wps365` | `1.0.1` | 以企业账号操作云文档、智能文档、智能表格、多维表、日历、会议、邮箱、通讯录与群聊 |

## 连接器目录结构

```text
example/
├── manifest.json       # 包信息、授权方式、运行时及工具策略
├── provider/           # Python Provider 与可选运行资源
├── locales/            # 各语言的界面文案
├── assets/             # 图标等展示资源
└── skills/             # 随连接器安装的 Agent Skill
```

连接器可以按自身需要增加 `patches/`、`NOTICE`、`PATCHES.md` 或构建脚本，但不应依赖其他连接器目录。通用设计与开发规范统一放在 [`docs/`](./docs/) 中。

## 开发流程

1. 新建独立且不含平台标识、版本号的连接器目录。
2. 编写 `manifest.json`，使用 `package_version` 管理版本。
3. 补齐所有声明语言的文案、图标和 Skill。
4. 仅在标准远程 MCP 无法表达协议时实现 Python Provider。
5. 校验当前连接器，通过真实服务验收后再生成 ZIP 包。

以 WeKnoraX 连接器为例，可在仓库根目录执行基础检查：

```bash
connector_dir=weknora
python -m compileall "$connector_dir/provider"
for file in "$connector_dir/manifest.json" "$connector_dir"/locales/*.json; do
  python -m json.tool "$file" >/dev/null
done
```

进入连接器目录后生成安装包：

```bash
zip -X -r ../weknora-1.1.0.zip . \
  -x '*/__pycache__/*' '*.pyc' '.DS_Store'
```

更完整的结构校验、Provider 协议、OAuth、工具策略和发布步骤见：

- [连接器安装包开发手册](https://ai-agent.fsxgt.cn/docs/development/connector-package-development)
- [可安装连接器框架设计](https://ai-agent.fsxgt.cn/docs/development/connector-framework-design)

## 安装与验收

在 Poco 管理后台上传单个连接器 ZIP，填写管理员配置并安装。随后分配 `feature.connector.<key>` 权限、发布连接器，并使用普通用户完成授权、工具发现和实际调用验收。更新时必须上传相同 Key 的更高语义版本。

## 安全说明

不要提交真实密钥、令牌或用户数据。Python Provider 和随包二进制会以受信任代码运行，合入前必须审查来源与行为；修改 vendored archive 时必须同步更新校验和。真实 OAuth、远程 MCP、网络、TLS 和权限行为必须在目标环境单独验证。
