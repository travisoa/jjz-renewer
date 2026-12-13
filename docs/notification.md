# 飞书通知

[返回 README](../README.md) · [系统任务部署](deployment.md) · [卡片规范](../.agents/skills/jjz-feishu-card/SKILL.md)

两种任务都通过本机 `lark-cli` 以机器人身份私信本人。卡片由 [jjz/feishu.py](../jjz/feishu.py) 生成，每辆车单独发送，车牌沿用程序输出的脱敏形式。

| 执行方 | 接收人来源 | 发送时机 |
| --- | --- | --- |
| 系统任务 | 当前车辆配置的 `[notify].feishu_open_id` | 带 `--notify` 且结果不是 `wait` |
| AI 代理 | 环境变量 `FEISHU_OWNER_OPEN_ID` | 按任务要求发送，包括明确要求通知的复查结果 |

## 本机准备

1. 安装 Node.js，运行 `npm install -g @larksuite/cli@1.0.98` 安装[飞书 CLI](https://www.npmjs.com/package/@larksuite/cli)。
2. 运行 `lark-cli config init` 创建或绑定飞书自建应用。开启机器人能力，授予 `im:message:send_as_bot` 权限，并将本人加入应用可用范围。
3. 本人运行 `lark-cli auth login` 授权，再运行 `lark-cli contact +get-user --as user` 查看自己的 `open_id`。该值只保留在本机私有配置或环境变量中。
4. 如需测试，可在本机设置好接收人环境变量后，由本人运行下方命令。该命令会实际发送一条私信。

```sh
lark-cli im +messages-send --as bot --user-id "${FEISHU_OWNER_OPEN_ID:?请先设置本人接收人}" --text "进京证通知测试"
```

## 系统任务通知

- 使用向导时，检测到 `lark-cli` 才会询问接收人。回车沿用提示中的值，输入 `-` 清空。未检测到 CLI 时保留原配置，但本次生成的任务不带通知参数。完成后核对每辆车的 `notify`。
- 手工配置时，将接收人填入车辆配置的 `[notify].feishu_open_id`，生成调度文件时加 `--notify`，例如 `python3 -m jjz schedule --notify`。该示例仅预演。若任务已经加载，按[部署说明](deployment.md)重新生成并加载。
- 生成时会将 CLI 和可找到的 Node.js 所在目录写入任务的 `PATH`。安装路径变化后需重新生成调度文件。

### 查看发送结果

运行日志中的 `notify` 表示发送结果，通知失败不改变办理结果或命令退出码。

| 字段值 | 含义 |
| --- | --- |
| `sent` | 卡片已发送 |
| `sent_text` | 卡片发送失败，已改发纯文本 |
| `failed` | 未发出，查看 `notify_reason` 和本机 CLI 配置 |
| 无此字段 | 未使用 `--notify` 或本次为 `wait`，包括未到期和等待审核 |

## 代理通知

将 `FEISHU_OWNER_OPEN_ID` 设在实际运行代理任务的环境中。代理执行办理命令时不带 `--notify`，统一使用 [jjz-feishu-card](../.agents/skills/jjz-feishu-card/SKILL.md) 生成卡片和备用文本。多车任务逐车保存脱敏结果，按配置区分发送去重键。无需为发送通知再次执行提交命令。
