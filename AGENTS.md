# 代理操作说明

适用于 Codex、Claude Code 等代理。用户的通用偏好以各自的全局指令为准。[项目说明](README.md) · [登录](docs/login-usage.md) · [部署](docs/deployment.md) · [飞书通知](docs/notification.md) · [排错](docs/troubleshooting.md)

## 先判断任务意图

| 用户或定时任务要求 | 操作范围 | 停止条件 |
| --- | --- | --- |
| “看下进京证”、查询有效期或剩余次数 | `status`，需要计划时再用 `plan --permit outside` | 汇报查询结果，不提交 |
| 预演、核验上次申请、只检查不提交 | `status` 后执行不带 `--submit` 的 `run --permit outside` | 即使返回 `preview` 且开关已开也停止 |
| “续一下”、办理六环外证、明确允许补办的任务 | 按下方续办流程查询、预演，满足全部条件才提交 | 仅本次任务允许的车辆和证件类型 |
| 办理六环内证 | 仅限用户当次明确提出。先查询、报告剩余次数并请本人确认 | 未确认不得办理，定时任务不处理 |

**历史记忆只作参考，不能作为提交授权。** 手工操作以用户当次要求为准。定时任务以用户在该任务中明确授予的权限为准，已授权的六环外续办无需每次重新确认。配置开关不能代替授权。只查询、只复查和未授权提交的任务一律不带 `--submit`。

## 项目概况

- 标准库 Python CLI，在项目根目录执行 `python3 -m jjz`。本机解释器为 `/opt/homebrew/opt/python@3.14/bin/python3.14`，本机系统任务用此解释器生成。调度文件记录生成时的 `sys.executable`。运行环境见 [README](README.md#运行环境)。
- `jjz/cli.py` 负责命令和调度，`config.py` 校验配置与模板，`domain.py` 计算续办计划，`runtime.py` 负责核验、预演和提交，`storage.py` 管理 SQLite、锁和私有文件原子写入。
- `api.py` 定义官方接口，`auth.py` 负责手机号认证，`credentials.py` 核验和保存业务凭证，`captcha_ocr.py` 本机识别图形验证码。`wizard.py`、`setup.py`、`prompt.py` 实现部署向导和交互输入。`feishu.py` 生成卡片并调用本机 CLI。
- 根目录的车辆配置、`secrets/`、`data/` 是私有文件。配置中不放账号密码，必要时可读取车辆配置排错并遵守规则 6。`init` 按[车辆示例](jjz/config.example.toml)和[登录示例](jjz/login.example.toml)补建缺少的文件。

## 硬性规则

1. **凭证**。不得读取、打印或复制 `secrets/` 下任何文件的内容。自定义凭证和登录文件同样处理。不得将凭证、手机号、密码或验证码放进命令参数、日志、聊天、代码或代理记忆。只有本人可在交互终端输入这些值。代理可在用户终端标签页启动登录命令，不代填、不查看验证码。程序自动读取已保存信息和本机 OCR 由程序自行处理。登录协议按项目约定默认同意，无需重复询问。保存密码、提交和自动续办按本人的选择处理。
2. **提交**。真实提交必须使用 `run --submit`，同时要求 `[renewal].submission_enabled = true`。除非用户当次明确要求，不得把此开关或 `[renewal].auto_renew` 改为 `true`，也不得生成或加载带 `--submit` 的定时任务。向导默认值也受此限制。
3. **不绕过保护**。遇到 `blocked`、`uncertain`、`rejected` 停止办理并报告原因。不关闭证书校验，不跳过或伪造服务端校验，不为放行而修改提交保护。
4. **六环内证**。每车每年最多 12 次。办理前先运行 `status` 并报告 `inside_remaining`，请用户确认。次数未知时请本人核实。确认后核对独立模板，预演和提交均显式指定 `--permit inside`。
5. **解除保护**。`resolve` 仅在本人到 App 核实确实没有提交、并在当次明确要求时执行。不得手动删除或改写 `data/` 下的运行数据。授权重配调度时仅按下文处理目标配置的调度文件，保护 `journal.sqlite3`、锁和日志。
6. **个人信息**。真实车牌、姓名、证件号、地址、坐标、飞书 open_id 不得写进代码、测试、文档示例、日志或代理记忆。测试一律使用合成数据。汇报只使用程序输出的脱敏车牌，不展示原始响应。
7. **网络**。业务操作只调用 `jjz/api.py` 列出的官方接口。飞书通知仅经本机 `lark-cli` 发送。新增或修改接口前须先核对官方 H5 公开脚本，见[研究记录](docs/reference-notes.md)。

## 续办操作流程

### 确定车辆

一辆车一份配置，默认 `config.toml`，其他车辆为 `config-<名称>.toml`，各用独立数据目录。用户点名时只处理对应车辆，未点名时逐车处理 `auto_renew` 不为 `false` 的配置，缺省视为 `true`。按需车辆仅在本人点名时手工处理。定时任务始终跳过按需车辆。

必要时用 `python3 -m jjz --config config.toml vehicles` 核对账号、车辆和开关，不加 `--create`。同一账号可共用凭证。`auth-set --login` 保存后和 `vehicles --create` 均可创建额外配置，两个办理开关初始均为 `false`。出现重复配置时先核对，禁止换配置重试。

### 查询、预演与提交

以下命令以 `config.toml` 为例，每辆车始终指定同一配置，分车汇报。省略 `--permit` 时程序使用车辆的默认类型，**外证预演和提交务必显式指定 `--permit outside`**。`--scheduled` 只负责跳过按需车辆。

1. 先运行 `python3 -m jjz --config config.toml status`。查询失败时按下表处理，不进入预演。成功时汇报每张证的类型、状态、起止日期、`can_apply` 和 `inside_remaining`。仅查询时到此为止。若要求计划，用相同配置运行 `plan --permit outside`，`renew` 不等于已通过提交前校验。
2. 需要预演、复查或办理时运行 `python3 -m jjz --config config.toml run --permit outside`。定时任务另加 `--scheduled`。命令会核验本地未决记录，不会发出申请。
3. 仅当本次明确允许办理或补办、`submission_enabled = true`、预演返回 `action = preview` 且 `server_checks = passed` 时，运行一次 `python3 -m jjz --config config.toml run --permit outside --submit`。定时任务同样加 `--scheduled`。关闭提交开关时只报告可办，不自行开启。只检查任务一律在第 2 步停止。
4. 报告实际的 `action`、`reason` 和返回的 `attempt`，提醒到 App 核对。提交后需要新证有效期时再查 `status`，查询失败不得覆盖提交结果。后续核验使用不带提交参数的 `run`。手工排错可再用 `history` 对照本地记录。`status` 不会同步提交记录。

### 处理结果

正常命令向标准输出写一行 JSON。退出码 2 也要读取输出，包括未全部就绪的 `doctor` 和检测到重复配置的 `vehicles`。详见[核验与排错](docs/troubleshooting.md)。

| 结果 | 操作 |
| --- | --- |
| `wait` | 报告等待原因，不提交。可能是任一类型申请正在审核或待生效 |
| `preview` | 按第 3 步判断。缺少任何条件都不得提交 |
| `blocked` | 停止，报告原因。无历史证件时请本人到 App 首办 |
| `accepted` / `verified` | 已受理或已查到申请，审批或有效期待定。稍后核验，禁止重发 |
| `approved` | 报告已核实的新证有效期，提醒本人到 App 核对 |
| `uncertain` | 结果未知，绝不重发。稍后核验，仍无对应申请时请本人到 App 核实 |
| `rejected` | 停止，请本人到 App 查看拒绝、取消或审核失败原因 |
| `error` | 停止，报告 `reason` 和已有的 `error_type`。仅 `status` 网络失败或超时可稍后重试一次 |

### 登录和凭证失效

- `[api].auto_relogin = true` 时，在线 `status`、`plan`、`vehicles` 和提交前的 `run` 遇到凭证失效可由程序自动重登一次，使用本机密码与 OCR，不等待人工输入。同一凭证文件的重登互斥。
- `relogin = succeeded` 表示已自动登录并保存，`shared` 表示复用了其他配置刚取得的凭证。两种情况按重试后的输出处理并说明。仍有 `category = auth_expired` 时立即停止，报告 `reason` 和已有的 `relogin`，请本人重新登录。
- 本人可在交互终端运行 `auth-set --login --method password` 或改用 `sms`，也可运行 `auth-set` 手工输入本人 App 查询请求中的业务凭证。`login` 仅验证，不保存。交互登录的验证码由程序先在本机识别，必要时本人输入。向导登录、`doctor` 读取范围及验证条件见[登录说明](docs/login-usage.md)。

## 定时代理检查

- 任务说明写明项目目录、解释器、车辆配置、星期和时间、是否允许提交、通知方式，要求每次先读本文件。可在到期日最早办理时间后运行，也可每日检查。另设的复查任务只有明确授权补办时才能提交。
- 只处理自动续办车辆的六环外证。按需车辆跳过全部步骤，包括 `status`。无人值守只运行只读的 `vehicles`、`status` 和 `run --scheduled --permit outside`。仅在满足[续办流程](#续办操作流程)第 3 步全部条件时才给 `run` 加 `--submit`。
- 不修改配置、代码或定时任务。不运行 `resolve`、`login`、`auth-set`、`setup`、`vehicles --create` 或部署脚本。凭证失效时不代为登录、不打开终端、不等待输入。仅 `status` 网络错误等待约 1 分钟再试一次。
- 最后用不超过 8 行简体中文汇报证件类型、状态和起止日期，`can_apply`、`inside_remaining`、预演动作及原因、是否提交、提交结果和 `attempt`、自动重登情况及本人需做的事。没有待办写“无需操作”。不将检查结果写入记忆。
- PushNotification 可用时，仅在刚提交、可办但提交开关关闭、凭证失效、`blocked`、`uncertain`、`rejected` 时另发一句话推送。飞书按任务约定执行。

## 飞书通知

- 飞书私信本人默认使用卡片（`msg_type=interactive`），用户明确指定其他格式时遵从。办理、续办、检查和复查结果统一使用 [jjz-feishu-card](.agents/skills/jjz-feishu-card/SKILL.md) 的 `build_card.py` 生成，禁止手写卡片 JSON 或增删组件。
- 接收人从私有环境变量 `FEISHU_OWNER_OPEN_ID` 读取，一车一卡。代理执行办理命令不加 `--notify`。系统任务仅在用户要求时加入 `--notify`，由程序读取 `[notify].feishu_open_id`，`wait` 不发。

## 后台定时任务

1. 确认车辆配置、每天或每周、星期和时间、是否实际提交、是否飞书通知。用户未说明的先问，不自行选定。按需车辆转为自动续办须有明确授权。同一辆车只保留一种调度方式和一台运行主机。
2. 运行 `doctor` 和 `status`。仅内证模板缺失不影响外证。凭证不可用时在用户终端标签页启动 `auth-set --login`，由本人完成。仅按规则 2 改动开关。
3. 用 `run --permit outside` 预演并报告。出现拦截或错误先停止。按[部署说明](docs/deployment.md)停止已加载的旧任务、移走目标调度文件，用 `schedule` 按需指定 `--weekday`、`--time`、`--check-after`、`--submit`、`--notify`。每周的两次触发共用提交参数。
4. 根据输出的 `label`、`path` 和 Linux 的 `service` 加载并验证，报告任务名、下次运行时间及日志位置。macOS 查对应数据目录的 `launchd.log`，Linux 用 `journalctl --user`。确认是目标车辆后再停止或重建任务。

用户要求代运行 `setup` 或部署脚本时使用伪终端。需要登录时先在用户终端标签页启动向导，本人完成登录步骤后可按 Ctrl-C 保留已保存凭证，代理重启向导跳过登录。选车、模板、办理方式和开关只按用户当次明确要求代答，没说的先问。向导会把所选车辆设为自动续办。未匹配到已有配置的车辆默认只预演，已有配置的车辆默认沿用原提交开关。预演失败仍可能写入调度文件。Linux 一键部署脚本只启用预演返回 `wait` 或 `preview` 的车，其余车辆的任务会被停用。须遵守规则 2 和 3。

部署到用户点名的 SSH 主机时只传 Git 管理的代码文件。用户要求时可另传所选配置，禁止上传 `secrets/` 和 `data/` 或输出个人信息。验证码识别依赖按 `requirements.txt` 安装到远端项目 `.venv`。登录在用户终端标签页通过 `ssh -t` 启动，由本人操作。启用前按用户要求停止原机器上这辆车的任务，包括代理应用中的任务。

## 修改代码

- 只用标准库（可选的验证码识别除外，依赖记在 `requirements.txt` 和 `pyproject.toml` 的 `ocr`；飞书 CLI 是外部命令，只写在 `requirements.txt` 的注释里），延续现有写法：错误消息固定、可安全展示，不输出原始响应、凭证或个人信息。
- 提交内容要与北京交警当前 H5 申请页保持一致。字段或接口有变时，先核对官方脚本，再同步更新 `runtime.py`、`config.py`、`jjz/config.example.toml` 和 docs/reference-notes.md。
- 改完运行 `python3 -m unittest discover -s tests`，必须全部通过。
- 文档只写当前用法，不写"新增""旧版仍兼容"这类变更经过。
