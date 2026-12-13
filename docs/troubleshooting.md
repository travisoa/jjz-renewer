# 检查结果与排错

[返回 README](../README.md) · [登录与凭证](login-usage.md) · [调度与日志](deployment.md) · [通知结果](notification.md#查看发送结果)

命令在项目根目录运行。以下示例针对 `config.toml`。多车时，在每个子命令前指定同一份配置，例如 `python3 -m jjz --config config-car2.toml history`。

## 检查配置

`python3 -m jjz doctor` 不联网。检查项均为 `ready` 时退出 0，有未就绪项时退出 2。请查看 JSON 的 `checks`。

| 检查项 | 检查内容和处理方式 |
| --- | --- |
| `live_query` | 服务源、车牌和本地业务凭证文件。通过后仍需用 `status` 验证凭证是否有效 |
| `outside_application` | 外证模板。按提示补全字段，核对在京地址和进京道路两组字段是否互斥 |
| `inside_application` | 内证独立模板。仅此项未就绪不影响外证 |
| `auto_relogin` | 仅开启自动重登时检查本地手机号与密码是否齐备。不会测试密码、图形验证码识别或网络 |

## 车辆与凭证

- `vehicles` 列出账号车辆和对应配置。若 `duplicates` 非空，命令退出 2，重复车辆的 `run` 会被拦截。核对各配置的任务和历史记录后只保留一份有效配置。请勿删除提交记录。
- `unmatched_configs` 表示共用当前凭证文件、但未出现在此账号车辆列表的配置。请核对登录账号、车牌和 App 绑定关系。`auth-set --login` 返回 `configs_error` 时，凭证已经保存，生成其他车辆配置的过程未完全成功。
- `category = auth_expired` 表示凭证失效。`relogin` 为 `succeeded` 表示自动重登成功，为 `shared` 表示复用了其他配置更新的凭证，为 `failed` 表示重登失败。同一凭证的重登最多等待 2 分钟。仍报凭证失效时请本人按[登录说明](login-usage.md)处理。
- `status` 查询出现网络超时时，可稍后重试一次。提交时超时请按下方的 `uncertain` 处理。遇到证书错误请检查系统时钟和网络，不关闭证书校验。

## 提交核验

先查看服务端证件。需要核对上次提交时，再运行不带提交参数的预演和本地历史查询。以下命令均不会提交新申请。

```sh
python3 -m jjz status
python3 -m jjz run --permit outside
python3 -m jjz history
```

- `status` 显示当前服务端记录，不改动提交历史。内证剩余次数为 `null` 时表示未知，应到 App 核实。
- `run` 进入核验流程后，先以车辆、证件类型和申请生效日匹配已有申请，再计算本次计划。预演也会更新已匹配记录的状态。若到达办理窗口，预演还会执行提交前校验。
- `history` 只读取本地提交记录。将提交结果的 `attempt` 与 `attempts[].key` 对照，再看 `state`。例如复查时 `run` 返回 `wait`，对应记录可能已经是 `approved`。

### 如何理解结果

| 命令结果或记录状态 | 含义和处理 |
| --- | --- |
| `wait` | 未到办理时间、存在审核中或待生效申请、有效内证尚未到最后一天，或定时任务跳过按需车辆。查看 `reason` |
| `renew` | `plan` 已算出申请日期，尚未进行完整校验 |
| `preview` | `run` 预演已通过，`server_checks = passed`，本次未提交 |
| `blocked` | 本次未提交。按原因检查首次办理、模板、重复配置、同一生效日的记录、可办标志和可选日期。需要同行人或路线信息时请到 App 办理。只因提交开关关闭被拦下时带 `server_checks = passed` |
| `submitting` | 本地已写入提交意图。进程中断后可能停在此状态，不能据此判断请求是否送达 |
| `uncertain` | 提交结果未知。不要重发，稍后核验。仍无对应申请时请本人到 App 核实 |
| `accepted` | 接口已受理，尚未查到对应申请，稍后核验 |
| `verified` | 已查到申请，审批结果或完整有效期仍待核实 |
| `approved` | 查到审核通过且有效期完整的记录。请到 App 核对有效期，注意区分待生效与生效中 |
| `rejected` | 请求被拒，或对应申请已取消、审核未通过。停止办理，到 App 查看原因 |
| `expired` | 同类型、同一生效日且有效期完整的旧申请已由服务端确认过期。程序保留记录并重新评估续办 |
| `error` | 检查 `reason`、`category` 和可能存在的 `error_type`。配置、网络或响应格式异常均可能导致错误 |

`blocked`、`uncertain`、`rejected` 和 `error` 的命令退出码为 2。调度日志中的退出码不能单独判定申请是否送达。提交前计划或北京时间日期发生变化时，程序会拦截本次提交，下一次重新查询并校验。

### 解除提交保护

仅在本人已到北京交警 App 核实**确实没有提交**，并确认需要解除这条记录时使用。先核对车辆、类型、生效日和完整的 `key`。代理还需取得用户当次明确授权。

```sh
python3 -m jjz resolve --attempt '<history 中的完整 key>' --confirmed-not-submitted
```

该操作只删除指定的本地保护记录，不会撤销官方申请。`verified`、`approved`、`expired` 不能解除。切勿通过删除或改写数据目录重试。
