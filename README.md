# 进京证定期续办

在 macOS 或 Linux 上查询进京证、预演办理流程、定时续办六环外证。六环内证按需手动办理。支持多辆车、凭证失效后自动重新登录、提交结果核验和飞书卡片通知。核心程序只依赖 Python 标准库。

[快速开始](#快速开始) · [日常命令](#日常命令) · [自动续办](#自动续办) · [登录与凭证](docs/login-usage.md) · [部署](docs/deployment.md) · [飞书通知](docs/notification.md) · [排错](docs/troubleshooting.md) · [代理操作](AGENTS.md)

**使用前请确认**

- 车辆已在北京交警 App 绑定。查询不到任何证件记录时，请先在 App 完成首次办理。只有另一类证件的记录时，程序可以按规则判断能否切换。
- 程序按普通驾驶人选项办理，固定发送 `rylx = "0"`。需要选择「港澳台及外籍人士」、登记同行人或填写行驶路线时，请使用 App。
- 申请地点和提交时所在位置均取自本地模板。定时任务不会读取手机实时定位，地点变化后请及时更新。办理结果和通行资格以官方 App 为准。

## 快速开始

在项目根目录运行以下命令，使用 Python 3.11 及以上版本。手机号登录另需 `openssl`，详见[运行环境](#运行环境)。Linux 服务器可直接使用[一键部署脚本](docs/deployment.md#linux-一键部署)。

只想了解程序输出时，可以先运行离线示例，无需配置或登录。

```sh
python3 -m jjz --config jjz/config.example.toml plan --permit outside \
  --fixture examples/state.json --at 2026-10-25T09:00:00+08:00
```

正式使用先运行 `python3 -m jjz init`。它按[车辆配置示例](jjz/config.example.toml)和[登录配置示例](jjz/login.example.toml)补建 `config.toml` 和 `secrets/login.toml`，权限为 `600`，不覆盖已有文件。然后选择以下一种配置方式。

### 方式一　向导配置定时任务

运行 `python3 -m jjz setup`，按提示登录、选车、填写六环外申请模板、选择每天或每周运行以及是否提交。向导完成登录后无需再运行 `auth-set`。

> **新车默认只预演。** 未匹配到已有配置时，在“实际提交”选项直接回车不会提交申请。需要到期自动提交时输入 `y`。已有配置的车回车沿用原提交开关。所选车辆都会开启 `auto_renew`，包括原本按需办理的车。

向导会保存配置并写入或替换调度文件，本次不提交申请。检查每辆车的 `preview` 和 `reason` 后，再按终端提示[加载任务](docs/deployment.md)。预演被拦截或出错时也可能写入文件。Linux 一键部署脚本只启用预演通过的车。

### 方式二　手工配置或仅查询

1. 在 `config.toml` 填写 `[vehicle].plate`。仅按需使用时设 `[renewal].auto_renew = false`。初始配置的 `submission_enabled` 为 `false`。
2. 示例默认开启 `[api].auto_relogin`。如需自动重登，先在 `secrets/login.toml` 填写手机号和密码，并安装[本机验证码识别工具](#运行环境)。不保存密码时将该开关设为 `false`。
3. 运行 `python3 -m jjz auth-set --login --method password`。未保存登录信息时，由本人在终端输入。也可选[短信登录或手工输入业务凭证](docs/login-usage.md)。
4. 运行 `python3 -m jjz status` 核对车辆和证件。仅查询时无需填写申请模板。
5. 需要办理时，按 App「进京信息」页填写 `[application]`，六环内使用独立的 `[inside_application]`。进京目的和区县代码见示例注释。已在京填在京地址，未在京填进京道路，另一组字段留空。所有坐标使用高德 GCJ-02 经纬度。
6. 运行 `python3 -m jjz doctor` 查看本地检查，再用 `python3 -m jjz run --permit outside` 预演。仅内证模板未填时 `doctor` 仍会退出 2，不影响外证。详见[检查结果](docs/troubleshooting.md#检查配置)。

## 日常命令

命令均以 `python3 -m jjz` 开头。指定车辆时将 `--config` 放在子命令前，例如 `python3 -m jjz --config config-car2.toml status`。正常执行时标准输出为一行 JSON，车牌已脱敏。

| 子命令 | 用途 |
| --- | --- |
| `status` | 查询每张证的类型、状态和起止日期，以及可办标志 `can_apply` 和内证剩余次数 `inside_remaining` |
| `plan --permit outside` | 计算办理日期。返回 `renew` 表示已到计划办理时间，尚未做提交前校验 |
| `run --permit outside` | 核验已有提交记录，到办理时间后执行提交前校验，本次不提交 |
| `run --permit outside --submit` | 满足办理条件且 `submission_enabled = true` 时实际提交 |
| `history` | 查看当前车辆的本地提交记录，不联网 |
| `vehicles` / `vehicles --create` | 列出账号车辆和配置。带 `--create` 时为未配置的车辆创建文件 |
| `doctor` | 离线检查凭证文件、模板和自动重登配置 |
| `login-check` / `login` / `auth-set` | 检查登录入口、验证登录或保存凭证，见[登录说明](docs/login-usage.md) |
| `schedule` | 生成系统调度文件，不加载。选项见[部署说明](docs/deployment.md) |

`plan` 和 `run` 省略 `--permit` 时读取 `vehicle.default_permit`，示例值为 `outside`。手动办理内证前先查询剩余次数、核对内证模板，再将预演和提交命令中的类型明确指定为 `inside`。

## 多辆车

一辆车一份配置、一个独立的 `[storage].data_dir`。默认使用 `config.toml`。同一账号的车辆可共用凭证和登录文件，不同账号分别指定 `api.auth_file` 和 `api.login_file`。

- `auth-set --login` 保存凭证后会为其他未配置的车辆创建文件，名称列在 `configs_created`。已有凭证时可直接使用 `vehicles --create`。这些文件沿用源配置的模板和登录设置，请逐车核对。
- 自动生成的文件依次使用 `config-car2.toml`、`config-car3.toml` 等，数据目录分别为 `data/car2`、`data/car3`。手工添加可运行 `python3 -m jjz --config config-car2.toml init`，再填写车牌和模板。自定义名称只用英文字母、数字、`-` 和 `_`。
- 上述额外配置的 `auto_renew` 和 `submission_enabled` 初始都为 `false`。`setup` 会按向导选项重新配置所选车辆。重复配置、未匹配车辆和凭证共享见[排错说明](docs/troubleshooting.md#车辆与凭证)。

## 自动续办

同一辆车只选一种调度方式，并且只在一台机器上运行。本地提交记录不跨机器共享。定时任务只办理六环外证。

| 方式 | 适用场景 | 执行方式 |
| --- | --- | --- |
| [系统定时任务](docs/deployment.md) | 本机或服务器长期运行 | 本人或代理配置一次，之后由 launchd 或 systemd 直接运行程序 |
| [AI 代理定时任务](docs/deployment.md#ai-代理定时任务) | 需要分别指定办理与只检查任务 | 代理应用按 [AGENTS.md](AGENTS.md) 执行，每次运行消耗代理用量 |

`auto_renew` 决定车辆是否参与定时运行，缺省为 `true`。`submission_enabled` 决定是否允许提交，缺省为 `false`。打开两个开关不会自动创建任务。

| 运行条件 | 对应行为 |
| --- | --- |
| `--scheduled` 且 `auto_renew = false` | 直接返回 `wait`，跳过该车 |
| 不带 `--submit` | 到期且校验通过后返回 `preview`，不提交 |
| 带 `--submit`，提交开关关闭 | 到期且校验通过后返回 `blocked` |
| 带 `--submit`，提交开关开启 | 到期且所有校验通过后提交，随后查询核验 |

系统默认每天检查一次。每周模式会运行**同一个任务**两次，默认间隔一小时，两次都有相同的提交权限。若复查时不允许提交，可使用[独立的代理任务](docs/deployment.md#ai-代理定时任务)分别安排办理与复查。

## 飞书通知

系统任务用 `--notify` 和配置中的 `[notify].feishu_open_id`，结果为 `wait` 时不发送。代理用项目技能和环境变量 `FEISHU_OWNER_OPEN_ID` 单独发送，不加 `--notify`。安装、授权和发送结果见[飞书通知说明](docs/notification.md)。

## 提交流程与保护

程序依次核对可办标志、车辆、驾驶人、同行人开关、人数、可选日期和路线要求，提交前再次核对北京时间及计划。程序先将提交意图写入 SQLite，再发出申请。超时或中断后保留记录，避免重复提交。

`status` 只查询服务端证件，不更新本地提交记录。需要核验上次申请时，运行不带 `--submit` 的 `run`，再用 `history` 查看记录。接口已受理不代表审核通过。结果不明时请勿重发、删除记录或清空数据目录。详见[提交核验与异常处理](docs/troubleshooting.md#提交核验)。

## 策略依据与限制

- [官方类型说明](https://jtgl.beijing.gov.cn/jgj/qaknowledge/325750668/325750929/744063797/index.html)：六环内证最长 7 天，载客汽车每年每车最多 12 次；六环外证每次 7 天，不限次数。资格和额度最终以服务端为准。
- [官方接续说明](https://jtgl.beijing.gov.cn/jgj/qaknowledge/325750668/325750929/744063862/index.html)：有效内证须在有效期最后一天提交接续申请；内证生效时外证作废。遇到审核中或待生效的申请时程序等待；内证仍有效、又没到最后一天时，不会自动切换到外证。
- [交管部门转载的办理时点说明](https://www.bjmtg.gov.cn/bjmtg/c104458/202310/98d1fd37fdc245e39c028c16cab0437f.shtml)：从外证切换到内证或内证已过期时，程序在北京时间 12:00 前计划当天生效，12:00 起计划次日生效。
- 外证默认在到期当天北京时间 08:00 后申请次日生效，提交前还要确认这一天在服务端可选日期内。`outside_lead_days = 1` 只在本人确认允许提前办理时使用。
- 账号绑定车辆数以 App 为准，程序不限制查询结果数量。

## 运行环境

| 依赖 | 要求 | 用途 | 已测试版本 |
| --- | --- | --- | --- |
| macOS | 开机、用户已登录并联网；睡眠时错过的定时任务在唤醒后补跑 | 进程锁（`fcntl`）、launchd 定时任务、用默认浏览器打开验证码图片 | — |
| Linux | 联网，装有时区数据（`tzdata`）；定时任务要在未登录时运行须开启 linger | 进程锁（`fcntl`）、systemd 用户定时任务；没有图形界面时输出验证码图片路径，由本人自行打开 | Debian 13 |
| Python | 3.11 及以上（标准库自带 `tomllib`） | 运行程序，核心功能不需要第三方包 | 3.14（macOS）、3.11（Debian 13） |
| `openssl` 命令 | 在 `PATH` 中，支持 `pkey`、`pkeyutl` | 手机号登录时按官方协议做 RSA 加密 | OpenSSL 3.6（macOS）、3.5（Debian 13）；macOS 自带的 LibreSSL 3.3 |
| `ddddocr`、Pillow（可选） | 按 [requirements.txt](requirements.txt) 装进项目 `.venv`，`.venv` 须与运行程序的解释器是同一个 Python 小版本 | 自动识别图形验证码 | ddddocr 1.6.1、Pillow 13.0（macOS） |
| `tesseract`（可选） | 在 `PATH` 中 | `ddddocr` 不可用时的备用识别 | — |
| `lark-cli`（可选） | 飞书 CLI，npm 包 `@larksuite/cli`，需要 Node.js；已用 `lark-cli config init` 绑定飞书机器人 | 系统定时任务的飞书通知 | 1.0.98（macOS） |
| 网络 | 能访问 `jjz.jtgl.beijing.gov.cn`（443、2443）、`bjt.beijing.gov.cn`、`portal.bjt.beijing.gov.cn`、`ssp.jtgl.beijing.gov.cn`；飞书通知另需访问 `open.feishu.cn` | 查询、提交前校验、手机号登录、飞书通知 | — |

```sh
# macOS 以 Homebrew 为例；已有 Python 3.11+ 和 openssl 时可跳过
brew install python openssl@3
# Debian 12+ / Ubuntu 24.04+；更早的发行版自带 Python 低于 3.11，需另装
sudo apt install python3 python3-venv openssl tzdata

# 可选：图形验证码自动识别。用运行程序的同一个 python3 创建 .venv
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

使用同一 Python 小版本创建虚拟环境和运行程序。识别优先使用当前解释器或项目 `.venv` 中的 `ddddocr`，再尝试 `tesseract`。识别失败时，交互登录由本人输入，无人值守登录停止。升级 Python 小版本后请重建虚拟环境和调度文件。

## 项目结构

- `jjz/` 包含命令行、接口、配置、续办计划、提交保护、登录、验证码识别和飞书通知。部署向导见 [wizard.py](jjz/wizard.py)，交互及配置写入见 [setup.py](jjz/setup.py)，终端掩码输入见 [prompt.py](jjz/prompt.py)。
- [AGENTS.md](AGENTS.md) 供代理执行，[CLAUDE.md](CLAUDE.md) 引用同一份规则。飞书卡片由[项目技能](.agents/skills/jjz-feishu-card/SKILL.md)和系统任务共用生成逻辑。
- `tests/` 为离线测试。在项目根目录执行 `python3 -m unittest discover -s tests`，无需安装可选依赖。
- 项目根目录下除 `pyproject.toml` 外的 TOML 文件、`secrets/`、`data/` 和 `.venv/` 均已列入 `.gitignore`。

## 参考与致谢

感谢 [bihongfly/jinjingzheng](https://github.com/bihongfly/jinjingzheng)。本项目参考了它 2026-01-12 的 main 提交 [`70ea970`](https://github.com/bihongfly/jinjingzheng/commit/70ea97006b66c541733222ff0bb4d6229e08b97b)，用到的内容包括：

- 证件查询和提交两个接口的路径，以及请求头 `Authorization` 的用法；
- 申请体字段的最初线索；
- 作者在 [issue #13](https://github.com/bihongfly/jinjingzheng/issues/13#issuecomment-3722585683) 中关于凭证来源的说明：续办用的是办理请求里的 `Authorization`，不是京通登录 token。

本项目没有复制该项目的源码。之后又对照北京交警官方 H5 页面，重新整理了提交字段和提交前校验，详见 [研究记录](docs/reference-notes.md)。该项目的 README 对商用、转载等有自定义限制；本仓库的许可只适用于本仓库自己的代码和文档。

感谢 [sml2h3/ddddocr](https://github.com/sml2h3/ddddocr)。图形验证码的自动识别使用这个库（MIT 许可），它作为可选依赖按 [requirements.txt](requirements.txt) 单独安装，本仓库不包含其代码。

## 许可

[PolyForm Noncommercial License 1.0.0](LICENSE)：可以免费用于个人、学习研究、非营利组织和政府机构等非商业用途，可以修改和再分发，但须附上许可证全文及其中的 `Required Notice` 署名行；**禁止任何商业用途**。

本项目与北京市公安局交通管理局无关，也不是官方客户端。使用者须用本人账号和真实信息办理，并自行承担使用后果；资格、额度和审核结果以官方为准。
