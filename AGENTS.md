# 代理操作说明

本文件供 Codex、Claude Code 等代理在本项目中工作时使用，内容包括续办操作流程、硬性规则和修改代码的约定。用户的通用偏好以各自的全局指令为准。

## 项目概况

- 标准库 Python CLI，入口 `python3 -m jjz`，需在项目根目录运行。本机解释器是 `/opt/homebrew/opt/python@3.14/bin/python3.14`，定时任务固定使用它。
- `jjz/`：`api.py` 官方接口与业务登录交换、`config.py` 配置与申请模板校验、`domain.py` 记录筛选与续办计划、`runtime.py` 执行与提交保护、`storage.py` SQLite 提交记录、进程锁与私有文件原子写入、`credentials.py` 凭证核验与保存、`auth.py` 手机号统一认证、`feishu.py` 飞书卡片生成与 lark-cli 发送、`setup.py` 交互提问与配置写入、`wizard.py` 部署向导（登录、选车、模板、办理方式）、`prompt.py` 显示为 `*` 的终端输入、`cli.py` 命令行。手机号加密通过标准库调用本机 OpenSSL。核心无第三方 Python 依赖；可选的验证码识别依赖列在 `requirements.txt`，装在同版本 `.venv`。环境要求见 README「运行环境」。
- 项目根目录下的 `.toml` 配置（`config.toml`、`config-*.toml`；`pyproject.toml` 除外）、`secrets/`、`data/` 是本机私有文件，已列入 `.gitignore`；对应示例是 `jjz/config.example.toml` 和 `jjz/login.example.toml`，`init` 只补建缺少的文件。配置文件不放账号密码，代理可以读取它排查问题（个人信息按规则 6 处理）。各配置数据目录下的 `journal.sqlite3` 是提交保护记录。
- 一辆车一份配置：默认 `config.toml`，其他车辆用 `config-<名称>.toml`，命令加 `--config` 指定，每份配置用独立的 `[storage].data_dir`。`vehicles` 只读列出账号下的车辆和对应配置；`auth-set --login` 保存凭证后、以及 `vehicles --create`，会为还没有配置的车生成 `config-car2.toml` 等，新配置的 `submission_enabled` 和 `auto_renew` 都是 `false`。`[renewal].auto_renew = false` 的车是按需办理，没写时为 `true`（自动续办）。同一账号下的车共用 `secrets/` 里的凭证和登录文件，自动重新登录按凭证文件互斥。说明见 README「多辆车」。
- 背景资料：[README](README.md)、[办理凭证获取](docs/login-usage.md)、[参考项目及与官方 H5 的差异](docs/reference-notes.md)。

## 飞书通知

- 用飞书私信本人通知办理、检查结果时，默认发卡片消息（`msg_type=interactive`）；用户明确要求其他格式时照办。
- 办理、续办、检查和复查结果统一使用项目技能 [jjz-feishu-card](.agents/skills/jjz-feishu-card/SKILL.md)，由该技能的 `build_card.py` 生成固定版式；不手写卡片 JSON，也不在生成结果上增删组件。
- 接收人 open_id 从环境变量 `FEISHU_OWNER_OPEN_ID` 读取，属于本机私有配置，不写进仓库。
- 系统定时任务带 `--notify` 时由程序自己发卡片：结果不是 `wait` 就调用本机 `lark-cli` 以机器人身份私信，接收人是配置的 `[notify].feishu_open_id`。卡片规则在 `jjz/feishu.py`，与技能的 `build_card.py` 共用。代理运行的命令不加 `--notify`，以免重复通知。

## 硬性规则

1. **凭证**：不读取、打印或复制 `secrets/` 下任何文件的内容（业务凭证 `authorization.txt`、登录手机号和密码 `login.toml`），更不把这些值放进命令参数、日志、聊天、代码或代理记忆。更新业务凭证只能由用户本人在交互式终端运行 `python3 -m jjz auth-set` 输入本人 App 查询请求里的凭证，或运行 `python3 -m jjz auth-set --login --method password`（也支持 `sms`），完成手机号登录和目标车辆查询核验后直接保存。配置的 `[api].auto_relogin = true` 时，`status`、`plan`、`run`、`vehicles` 遇到凭证失效会由程序自己用 `secrets/login.toml` 的密码和本机 OCR 登录一次，核验后保存新凭证再重新执行；验证码识别不出或登录失败就直接报错，不等人输入。用户使用本项目即视为同意相关协议，程序内所有 `yes` 确认默认同意，不再询问。`setup` 在交互式终端按提示登录（手机号、密码显示为 `*`）、选择车辆、填写申请模板和办理方式，并生成定时任务；它会写入 `submission_enabled` 和 `auto_renew`。用户要求时，代理可以运行 `setup` 和部署脚本并代答提示：选车、申请模板、办理方式和提交开关只按用户当次明确说的填，没说的先问，提交开关和自动续办同时受规则 2 约束；手机号、密码和验证码仍由用户本人输入。密码登录在 `secrets/login.toml` 配置了手机号和密码时由程序自行读取，只有 `login`、`auth-set --login` 和自动重新登录会读它。图形验证码由本机 OCR 识别并填入；交互登录时未识别出结果，或官方连续三次判定验证码错误，才由本人输入。代理可以在用户的终端标签页里启动这些命令，但不得替用户输入账号、密码或验证码，也不得读取终端里的验证码。`login` 只验证、不保存。获取方法见 [docs/login-usage.md](docs/login-usage.md)。
2. **提交**：只有 `run --submit` 会提交申请，且要求 `[renewal].submission_enabled = true`。除非用户在当次对话中明确要求，代理不得把这个开关或 `[renewal].auto_renew` 改成 `true`，也不得生成或加载带 `--submit` 的定时任务。
3. **不绕过保护**：程序返回 `blocked`、`uncertain`、`rejected` 时停下并报告原因。不要关闭证书校验，不要跳过或伪造服务端校验，不要为了放行而修改提交保护逻辑。
4. **六环内证**：每车每年最多 12 次。只在用户当次明确要求时办理，办理前先用 `status` 报告 `inside_remaining` 并请用户确认。
5. **解除保护**：`resolve` 只在用户本人到 App 核实确实没有提交、并在当次明确要求时执行。不要删除或改写 `data/` 下的文件。
6. **个人信息**：车牌、姓名、证件号、地址、坐标、飞书 open_id 不得写进代码、测试、文档示例、日志或代理记忆。测试一律用合成数据。程序输出已经脱敏，汇报时沿用脱敏后的车牌。
7. **网络**：只调用 `jjz/api.py` 中列出的官方接口；飞书通知只通过本机 `lark-cli` 发送（`run --notify`）。新增或修改接口前，先对照官方 H5 公开脚本核实（见 docs/reference-notes.md）。

## 续办操作流程

用户让你"看下进京证""续一下"，或者定时代理执行时，按下面的顺序处理。所有命令都输出一行 JSON：退出码 0 表示正常；2 表示 `blocked`、`uncertain`、`rejected`、`error`，或检查未全部就绪。

项目根目录有多份配置（`config.toml`、`config-*.toml`）时，用户点名了车辆就只处理对应配置；没点名就逐份处理 `auto_renew` 不为 `false` 的配置，按需办理的车不处理。要确认车辆和配置的对应关系或各配置的 `auto_renew`，运行只读的 `python3 -m jjz vehicles`。每条命令都带上同一个 `--config <文件>`，汇报时分车说明。

1. 运行 `python3 -m jjz status`（只读）。
   - `action: error` 且 `category: auth_expired`：凭证失效。开启 `auto_relogin` 时程序已自动登录过一次，`relogin: failed` 和 `reason` 说明失败原因。停下，请用户按 docs/login-usage.md 重新取得凭证，再在终端运行 `auth-set`。
   - 输出带 `relogin: succeeded`：程序已自动重新登录并保存新凭证；带 `relogin: shared`：使用同一凭证的其他配置刚登录过，本次直接用了新凭证。两种情况输出都是重新执行后的结果，照常处理，汇报时说明。
   - 其他 `error`：报告 `reason`，带 `error_type` 时一并报告。`接口网络请求失败或超时` 可以稍后重试一次。
   - 正常：报告每张证的类型、状态、起止日期，以及 `can_apply`（服务端当前是否允许新申请）和 `inside_remaining`（内证剩余次数）。
2. 运行 `python3 -m jjz run`（默认六环外，只预演、不提交），按下表处理返回的 `action`。
3. 返回 `preview` 且 `server_checks: passed` 时：
   - 如果 `submission_enabled` 已是 `true`，运行 `python3 -m jjz run --submit`。
   - 否则告诉用户现在可以办理，按规则 2 等用户决定。
4. 提交之后报告 `action` 和 `attempt`，并提醒用户到 App 核对证件和有效期。之后再次运行 `status` 或 `run`，程序会自动核验结果，不会重复提交。
5. macOS 定时任务的输出在该配置数据目录下的 `launchd.log`（`config.toml` 默认是 `data/launchd.log`），每次运行追加一行 JSON，要看最近结果，读最后几行即可。Linux 的输出在 systemd 日志里，单元名是 `jjz-renew-<配置文件名>`，如 `journalctl --user -u jjz-renew-config.service -n 5 -o cat`。

| `action` | 含义 | 代理应对 |
| --- | --- | --- |
| `wait` | 有审核中/待生效申请，未到续办日或最早时间，内证仍有效，或定时运行跳过了按需办理的车 | 无需操作，报告 `reason` |
| `preview` | 已到续办时间且服务端校验全部通过，本次未提交 | 按第 3 步处理 |
| `blocked` | 模板不完整、服务端校验未通过、已有同日提交记录、同一辆车有多份配置，或状态需人工核对 | 停下，报告 `reason`；带 `category: auth_expired` 时按凭证失效处理 |
| `accepted` | 接口已受理，查询中还没看到新证 | 不要重发，稍后再查 |
| `verified` | 服务端已有对应申请，审批结果或有效期待定 | 稍后再查 |
| `approved` | 查到审核通过的新证 | 报告新证有效期，提醒到 App 核对 |
| `uncertain` | 提交时超时或网络中断，结果未知 | 绝不重发；稍后再查，若仍没有对应申请，请用户到 App 核实 |
| `rejected` | 服务端拒绝了这次提交 | 停下，请用户到 App 查看原因 |
| `error` | 配置、网络或凭证问题；带 `error_type` 的是程序内部错误 | 按第 1 步处理 |

## 定时代理检查

Claude 应用里的定时任务可以无人值守地运行本节流程，任务名称和运行时间由用户按自己的证件周期设置。六环外证每次 7 天，`outside_lead_days = 0` 时到期当天申请、次日生效，所以续办任务安排在每个周期的到期日、`earliest_time` 之后运行即可；每天运行也无妨，未到续办日时只返回 `wait`。同一天可以再安排一次复查，兼作当天的重试；提交保护会防止重复提交，两次同时运行时进程锁会让后一次报错退出。定时任务完全按"续办操作流程"执行，只处理六环外证。多辆车时，任务说明里写明要处理的配置文件，每辆车可以单独建任务、按各自证件周期安排时间；没写明时按流程逐份处理。定时代理只处理自动续办的车：`run` 和 `run --submit` 都加 `--scheduled`，按需办理（`auto_renew = false`）的车会直接返回 `wait`，这类配置也不运行 `status`。用户让代理代建这类任务时，任务内容写明工作目录、解释器、配置文件、是否提交和通知方式，并要求每次运行先读本文件；提交开关按规则 2 处理。

- 无人值守时只运行 `status`、`run` 和只读的 `vehicles`，满足第 3 步条件时再运行 `run --submit`。不修改配置文件、代码和定时任务，不运行 `resolve`、`login`、`auth-set`、`setup`、`vehicles --create` 和部署脚本。
- 自动重新登录只由程序在 `status`、`run`、`vehicles` 内部完成。输出仍是凭证失效（`category: auth_expired`）时立即结束本次运行，按下方要求汇报并推送，请用户本人重新登录。代理自己不尝试登录，不在终端标签页启动需要输入的命令，不等待用户输入，也不反复重试。
- `status` 出现网络类 `error` 时，等约 1 分钟重试一次。
- 最后用不超过 8 行的简体中文汇报：每张证的类型、状态、起止日期；`can_apply`、`inside_remaining`；`run` 的 `action` 和 `reason`；是否提交，以及提交结果的 `action` 和 `attempt`；是否自动重新登录（`relogin`）；需要用户本人做的事（没有就写"无需操作"）。车牌只用程序输出的脱敏形式。
- 以下情况，在 PushNotification 工具可用时，再发一条一句话推送，内容与汇报一致：刚提交了申请、已可办理但提交开关未开、凭证失效、`blocked`、`uncertain`、`rejected`。其余情况不发推送。
- 检查结果是临时状态，不写入 mem0 或其他记忆。

## 后台定时任务

系统定时任务由 launchd 或 systemd 直接运行本程序，有两种配置办法，结果相同：用户本人运行 `setup` 或部署脚本，或者由代理按用户要求配置。它和 AI 代理定时任务（上一节）的区别见 README「自动续办」，同一辆车选一种。

用户要求代理配置系统定时任务时：

1. 先确认用户说清了配置文件、每天还是每周、星期和时间、是否实际提交、是否飞书通知；没说的先问，不自行选定。
2. 运行 `doctor` 和 `status`。凭证不可用时，在用户的终端标签页里启动 `auth-set --login`，由用户输入。
3. 用户当次明确要求实际提交时，才把该配置的 `submission_enabled` 改为 `true`（规则 2）。
4. 运行 `run` 预演并报告结果，再运行 `schedule`，按要求加 `--submit`、`--weekday`、`--time`、`--notify`。已有调度文件时，先停止旧任务并移走旧文件。
5. 用下面的命令加载任务，报告任务名、下次运行时间和日志位置。

用户要求用 `setup` 或部署脚本配置时，代理按规则 1 运行并代答。向导只在终端里运行，代理用伪终端启动它。需要登录时，先在用户的终端标签页里启动 `setup`，用户完成登录一步后按 Ctrl-C 取消，凭证已保存；代理再运行向导，跳过登录并回答其余提示。

部署到用户点名的 SSH 主机时另外注意：只上传 git 管理的代码文件，不复制 `secrets/` 和 `data/`；配置文件在用户要求时可以复制过去，输出里不展示其中的个人信息；验证码识别依赖按 `requirements.txt` 装进该主机的 `.venv`；登录在用户的终端标签页里通过 `ssh -t` 启动，由用户输入；启用前按用户要求停掉这辆车在原机器上的定时任务，包括代理应用里的。

```sh
# 固定六环外；默认每天一次，时间默认 earliest_time 后 10 分钟，以运行定时任务的主机本地时间为准；文件已存在时先移走
python3 -m jjz schedule                               # 每天一次，只预演
python3 -m jjz schedule --submit                      # 每天一次，实际提交，须遵守规则 2
python3 -m jjz schedule --submit --weekday 7 --time 08:10   # 每周日办理，1 小时后同一任务再运行一次，核对并兼作重试（--check-after 改间隔）
python3 -m jjz schedule --submit --notify            # 需要本人处理时发飞书卡片；须先配置 [notify] 和 lark-cli，见 README「飞书通知」
plutil -lint data/local.jjz.renew.config.plist
launchctl bootstrap "gui/$(id -u)" "$PWD/data/local.jjz.renew.config.plist"
launchctl print "gui/$(id -u)/local.jjz.renew.config"
launchctl list | grep local.jjz.renew   # 已加载的全部续办任务；停止或排查时以这里列出的任务名为准
launchctl bootout "gui/$(id -u)/local.jjz.renew.config"
```

任务名是 `local.jjz.renew.<配置文件名>`，每周排法的两次运行在同一个任务里，plist 默认写在该配置的数据目录；其他车辆加 `--config`，后续命令用 `schedule` 输出的 `label` 和 `path`。用每天还是每周、星期和时间由用户决定，代理不自行选定。按需办理（`auto_renew = false`）的配置不生成任务；任务运行的是 `run --scheduled`，配置改为按需办理后任务直接跳过这辆车。Mac 必须开机、用户登录且联网；睡眠时错过的运行在唤醒后合并补跑一次。

Linux 上 `schedule` 生成 systemd 用户单元 `jjz-renew-<配置文件名>.service` 和 `.timer`，写在该配置的数据目录，用 `systemctl --user link` 和 `enable --now` 启用；`systemctl --user list-timers 'jjz-renew*'` 列出已启用的全部续办定时器。服务器一键部署用 `scripts/deploy-linux.sh`：它安装依赖、下载或更新项目、运行 `setup`，再启用定时任务和开机自启，需要在终端里交互输入；代理按规则 1 运行和代答。命令见 README「自动续办」。同一辆车只在一台机器上运行定时任务，提交记录不跨机器共享。

## 排错

- `doctor` 只报内证模板未填写时，不影响六环外的自动续办。

## 修改代码

- 只用标准库（可选的验证码识别除外，依赖记在 `requirements.txt` 和 `pyproject.toml` 的 `ocr`；飞书 CLI 是外部命令，只写在 `requirements.txt` 的注释里），延续现有写法：错误消息固定、可安全展示，不输出原始响应、凭证或个人信息。
- 提交内容要与北京交警当前 H5 申请页保持一致。字段或接口有变时，先核对官方脚本，再同步更新 `runtime.py`、`config.py`、`jjz/config.example.toml` 和 docs/reference-notes.md。
- 改完运行 `python3 -m unittest discover -s tests`，必须全部通过。
- 文档只写当前用法，不写"新增""旧版仍兼容"这类变更经过。
