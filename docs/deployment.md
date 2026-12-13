# 自动续办部署

[返回 README](../README.md) · [飞书通知](notification.md) · [排错](troubleshooting.md)

每辆车只在一台机器上使用一种调度方式。系统任务由本人或代理完成部署，运行时不需要代理。AI 代理任务适合分别指定办理和只检查两种操作。

| 需求 | 入口 |
| --- | --- |
| 交互配置车辆与时间 | [配置向导](#配置向导) |
| 已有配置，手工启用任务 | [生成调度文件](#生成调度文件) → [macOS](#macos) 或 [Linux](#linux) |
| 在 Linux 服务器上安装并启用 | [一键部署](#linux-一键部署) |
| 让代理操作 | [代理配置系统任务](#代理配置系统任务)或 [AI 代理定时任务](#ai-代理定时任务) |

## 配置向导

在项目根目录运行。Linux 一键部署已包含这两个步骤。

```sh
python3 -m jjz init
python3 -m jjz setup
```

1. 凭证有效时可以跳过登录。否则先用密码登录，失败可改用短信。手机号、密码和验证码由本人操作。是否保存密码和是否启用自动重登按提示选择。
2. 从账号的车辆列表选车，多个编号用空格分隔。未绑定的车先在北京交警 App 绑定，输入 `r` 刷新。检测到 `lark-cli` 时可为所选车辆统一设置[飞书接收人](notification.md)。
3. 逐车填写外证申请模板。新车可能沿用上一辆车的地点作为默认值，回车前核对。选择每天或每周、运行时间和提交方式。**所选车辆都会开启定时检查。新车默认只预演，已有配置的车默认沿用原提交开关。** 输入 `y` 允许校验通过后提交，输入 `n` 只预演。
4. 向导保存配置、执行预演、写入调度文件。查看 `vehicles[]` 中的 `config`、`preview`、`reason`、`submission`、`notify` 和 `runs`。对应的 `loaded: false` 表示向导未加载任务。正常返回 `wait` 或 `preview` 时按末尾提示加载，无需再运行 `schedule`。

**预演出错或被拦截时，向导仍可能写入调度文件。** 手工部署请先[排查原因](troubleshooting.md)再加载。一键部署只启用预演通过的车，并停用其余车辆的原任务。单独运行向导时，中途取消会保留已保存的凭证及已完成的车辆配置。

重跑向导会替换所选车辆的调度文件，默认沿用首次运行时间、星期和已匹配车辆的提交开关。每周复查间隔固定为 60 分钟。已加载的任务需重新加载才会使用新时间和命令参数，配置开关则在每次运行时读取。

## 生成调度文件

已有手工配置时，先按[快速开始](../README.md#快速开始)检查凭证和外证模板，再运行 `python3 -m jjz run --permit outside` 预演。确认结果后选择一条生成命令。以下示例均使用默认配置和数据目录。

| 调度方式 | 命令 |
| --- | --- |
| 每天预演 | `python3 -m jjz schedule` |
| 每天实际办理 | `python3 -m jjz schedule --submit` |
| 每周日 08:10 办理，09:10 核验并可补办 | `python3 -m jjz schedule --weekday 7 --time 08:10 --submit` |
| 指定另一辆车，每天预演并通知 | `python3 -m jjz --config config-car2.toml schedule --notify` |

- `schedule` 仅生成文件，不自动加载或覆盖。按需车辆无法生成调度文件。任务固定运行 `run --scheduled --permit outside`。实际提交还要求配置中的 `submission_enabled = true`。
- 默认时间比 `earliest_time` 晚 10 分钟，最晚 23:59。`--time HH:MM` 不得早于该配置值。调度使用主机本地时间，续办计划按北京时间计算，请核对主机时区。
- `--weekday` 为 1 至 7，依次表示周一至周日。第二次运行默认间隔 60 分钟，`--check-after` 可设 10 至 1440 分钟，跨日时顺延。两次使用相同的提交参数，未提交过且符合条件时，第二次也可办理。
- 使用 `--notify` 前先[配置飞书](notification.md)。任务使用生成时的 Python 解释器和项目路径。更换解释器或移动项目后，请停止旧任务并重新生成。
- 其他车辆或自定义数据目录请使用输出中的 `label`、`path` 和 Linux 的 `service`。排查或重建时只处理目标车的调度文件，保留提交记录、运行锁和日志。

## macOS

Mac 需要开机、用户已登录并联网。睡眠期间错过的运行在唤醒后合并补跑一次。

```sh
plutil -lint data/local.jjz.renew.config.plist
launchctl bootstrap "gui/$(id -u)" "$PWD/data/local.jjz.renew.config.plist"
launchctl print "gui/$(id -u)/local.jjz.renew.config"
launchctl list | grep local.jjz.renew
tail -n 5 data/launchd.log
```

停止时运行 `launchctl bootout "gui/$(id -u)/local.jjz.renew.config"`。手工重建时先停止任务、移走旧 plist，再运行 `schedule` 并加载。向导已替换文件时，只需停止旧任务再加载。

## Linux

使用运行任务的账号登录，确认能访问 systemd 用户实例。生成的服务和定时器分别为 `jjz-renew-config.service`、`jjz-renew-config.timer`。

```sh
systemctl --user link "$PWD/data/jjz-renew-config.service"
systemctl --user enable --now "$PWD/data/jjz-renew-config.timer"
systemctl --user list-timers 'jjz-renew*'
journalctl --user -u jjz-renew-config.service -n 5 -o cat
```

需要在尚未登录时运行，可用 `loginctl enable-linger "$USER"` 开启 linger。定时器设置了 `Persistent=true`，恢复运行时会补跑一次错过的任务。

先确认当前没有正在提交的申请，再运行 `systemctl --user disable --now jjz-renew-config.timer jjz-renew-config.service` 停止定时器并解除旧链接。手工重建时再移走原目录中的服务与定时器文件，重新生成并启用。

## Linux 一键部署

以运行定时任务的用户直接登录服务器。已有项目时，在根目录运行 `scripts/deploy-linux.sh`。也可在 Bash 终端运行以下命令。

```sh
bash <(curl -fsSL https://raw.githubusercontent.com/travisoa/jjz-renewer/main/scripts/deploy-linux.sh)
```

脚本检查 systemd 用户实例，按需通过 apt、dnf 或 yum 安装 Git、Python 3.11+、OpenSSL、时区数据和 CA 证书。安装系统包需 root 或 sudo。项目默认位于 `~/jjz-renewer`，可用 `JJZ_DIR` 指定。从已有项目运行时使用该目录，并尝试快进更新。

按提示选装本机验证码识别、飞书 CLI 或 tesseract，随后进入[配置向导](#配置向导)。向导正常结束后，脚本为预演返回 `wait` 或 `preview` 的车辆替换并启用任务。预演未通过的车辆停用原任务，汇总中会写明原因。随后询问是否开启 linger。最后核对每辆车的运行时间和提交方式。

## 代理配置系统任务

代理按 [AGENTS.md](../AGENTS.md#后台定时任务) 先检查再部署。示例中的车辆、时间、是否提交和通知均可按需调整。

> 将 config.toml 设为自动续办。配置本机系统任务，每周日 08:10 办理六环外证，09:10 核验并允许补办。开启实际提交和飞书通知。加载后报告任务名、下次运行时间和日志位置。

> 将项目部署到指定的 SSH 主机，使用本机 config.toml，开启自动续办和实际提交，每天 08:10 办理六环外证，不发飞书通知。安装验证码识别，开启 linger。登录由我在终端完成。启用前停用这辆车在原机器上的定时任务。

## AI 代理定时任务

代理应用须在任务触发时可用，机器需开机联网。代理每次读取 [AGENTS.md](../AGENTS.md#定时代理检查)，以任务说明中的明确授权决定是否提交。历史记忆不提供提交权限。已授权的外证续办无需逐次确认。预演和提交均显式指定 `--scheduled --permit outside`。下例将办理和复查分开。

> 为本项目的 config.toml 车辆开启自动续办和实际提交，创建两个六环外证任务。每周日 08:10 办理，通过校验后提交。09:10 仅复查，任何情况下都不提交。两次结果都用飞书卡片私信给我。

使用飞书前请[配置代理接收人](notification.md#代理通知)。不使用飞书时可改为代理应用内汇报。
