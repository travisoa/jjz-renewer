"""Setup wizard: log in, pick the account's vehicles, then fill each one's template and schedule.

Run in a terminal through `python3 -m jjz setup` or scripts/deploy-linux.sh, by the owner or by an
agent answering for them as AGENTS.md allows. The phone number, password and captcha are always
typed by the owner, masked. Each step is saved when it is done, so running the wizard again picks
up where it stopped.
"""

from __future__ import annotations

from argparse import Namespace
from dataclasses import replace
import re
import shutil

from .api import ApiClient, ApiError
from .auth import AuthError
from .cli import (_can_apply, _hhmm, _minutes, _vehicle_configs, current_schedule, default_start,
                  interactive_login, load_commands, new_vehicle_config, render_schedule)
from .config import CLOCK, PLACEHOLDER_PLATE, ConfigError, load_config
from .domain import DomainError, account_vehicles
from .feishu import ACTIONS
from .prompt import masked_input
from .runtime import execute, mask_plate
from .setup import Prompts, ask_template, choice, open_id, phone, read_line, required, say, update_file
from .storage import BusyError


CANCELLED = "已取消；已保存的登录凭证和已填完的车辆配置会保留，重新运行可继续"


def run_wizard(settings, read=read_line, secret=masked_input):
    ask = Prompts(read, secret)
    if not settings.plate:
        # The account is queried before a vehicle is picked; an empty plate is taken over like the example's.
        settings = replace(settings, plate=PLACEHOLDER_PLATE)
    try:
        relogin = _login(settings, ask)
        chosen = _choose(settings, ask)
        receiver = _receiver(settings, ask)
        taken = {config.data_dir for config in _vehicle_configs(settings).values()}
        base, vehicles = settings.config_path, []
        for plate, path, configured in chosen:
            if path is None:
                # A new vehicle copies the one just filled in, so shared answers become its defaults.
                path = new_vehicle_config(settings, base.read_text(encoding="utf-8"), plate, taken)
            vehicles.append(_configure(plate, path, ask, relogin, receiver, configured))
            base = path
    except (EOFError, KeyboardInterrupt):
        say("")
        raise ConfigError(CANCELLED) from None
    return {"vehicles": vehicles, "auto_relogin": relogin}


def _credential_works(settings):
    try:
        account_vehicles(ApiClient(settings).state())
    except (ConfigError, ApiError, DomainError, OSError):
        return False
    return True


def _login(settings, ask):
    """Log in unless the saved credential still works; returns whether auto relogin is on."""
    say("【登录】")
    saved_phone, saved_password = settings.read_login()
    saved = bool(saved_phone and saved_password)
    typed, saved_failed = None, False
    if not (_credential_works(settings) and ask.confirm("已有可用的登录凭证，跳过登录", True)):
        typed, saved_failed = _log_in(settings, ask, saved)
    if typed:
        if ask.confirm("在本机保存手机号和密码，凭证失效时自动重新登录", True):
            path = settings.login_file
            base = path.read_text(encoding="utf-8") if path.exists() else "[login]\n"
            update_file(path, {("login", "phone"): typed[0], ("login", "password"): typed[1]}, base)
            return True
        return False
    if saved:
        if saved_failed:
            say("  已保存的手机号和密码这次没有登录成功。")
        return ask.confirm("凭证失效时用已保存的手机号和密码自动重新登录", not saved_failed)
    say("  未保存密码；凭证失效后需要重新运行本向导登录。")
    return False


def _log_in(settings, ask, saved):
    """Log in and save the credential.

    Returns the typed phone and password, or None, and whether the saved ones failed to log in.
    """
    use_saved = saved and ask.confirm("用已保存的手机号和密码登录", True)
    method, number, password, saved_failed = "password", None, None, False
    for attempt in range(3):
        if method == "password" and not use_saved and password is None:
            number = ask.ask_secret("登录手机号", phone)
            password = ask.ask_secret("京通登录密码", required)
        elif method == "sms" and number is None:
            number = ask.ask_secret("登录手机号", phone)
        try:
            if use_saved and method == "password":
                interactive_login(settings, "password", save=True, account=True)
            else:
                interactive_login(settings, method, save=True, account=True, phone=number, password=password)
            say("  登录成功，凭证已保存。")
            return ((number, password) if method == "password" and not use_saved else None), saved_failed
        except (AuthError, ApiError) as error:
            say(f"  登录未成功：{error}")
        saved_failed = saved_failed or use_saved
        if attempt == 2:
            raise ConfigError("登录三次未成功，请稍后重新运行")
        again = ask.ask("重新输入手机号和密码填 1，改用短信验证码填 2", "1", choice("1", "2"))
        method, use_saved, password = ("sms" if again == "2" else "password"), False, None


def _picks(count):
    def check(value):
        if value.lower() == "r":
            return "r"
        if not count:
            raise ValueError("账号下还没有车辆；在 App 绑定后输入 r 刷新")
        parts = [part for part in re.split(r"[\s,，]+", value) if part]
        picks = [int(part) for part in parts if part.isascii() and part.isdigit()]
        # Compared as numbers, so 1 and 01 count as the same vehicle.
        if not picks or len(picks) != len(parts) or len(set(picks)) != len(picks) or not all(
                1 <= pick <= count for pick in picks):
            raise ValueError(f"请填 1 到 {count} 的编号，多个用空格分隔，或输入 r 刷新")
        return picks
    return check


def _choose(settings, ask):
    """List the account's vehicles.

    Returns (plate, config path or None for a new one, whether that config was already the vehicle's)
    per pick. A config that cannot be read may already cover a vehicle, so it stops the wizard.
    """
    while True:
        say("\n【选择车辆】")
        account = account_vehicles(ApiClient(settings).state())
        configs = _vehicle_configs(settings)
        covering = {}
        for path, config in configs.items():
            covering.setdefault(config.plate, []).append(path)
        for index, (plate, vehicle) in enumerate(account, 1):
            can = _can_apply(vehicle)
            kinds = "、".join(name for permit, name in (("outside", "六环外"), ("inside", "六环内")) if can[permit])
            files = covering.get(plate)
            say(f"  {index}. {mask_plate(plate)}  可办：{kinds or '暂不可办'}  "
                + (f"配置：{files[0].name}" if files else "未配置"))
        if not account:
            say("  账号下还没有绑定车辆。")
        say("  未绑定的车请先在北京交警 App 绑定，然后输入 r 刷新列表。")
        picks = ask.ask("选择车辆编号（多个用空格分隔）", "1" if len(account) == 1 else "", _picks(len(account)))
        if picks != "r":
            break
    # A fresh config.toml still has the example plate; the first new vehicle takes it over.
    fresh = settings.plate == PLACEHOLDER_PLATE
    chosen = []
    for index in picks:
        plate = account[index - 1][0]
        files = covering.get(plate, [])
        if len(files) > 1:
            raise ConfigError(f"{mask_plate(plate)} 有多份配置：" + "、".join(path.name for path in files)
                              + "；提交记录互不相通，请只保留一份后重新运行")
        if files:
            path = files[0]
        elif fresh:
            path, fresh = settings.config_path, False
        else:
            path = None
        chosen.append((plate, path, bool(files)))
    return chosen


def _receiver(settings, ask):
    """Ask for the Feishu receiver once for every vehicle; None, leaving configs as they are, without lark-cli."""
    if not shutil.which("lark-cli"):
        return None
    say("\n【飞书通知】需要你处理时由 lark-cli 机器人私信卡片；不发通知填 -。")
    say("  查 open_id：lark-cli auth login 后运行 lark-cli contact +get-user --as user。")
    return ask.ask("接收人 open_id", settings.feishu_open_id, open_id)


def _clock(earliest_time):
    earliest = _minutes(earliest_time)

    def check(value):
        if not CLOCK.fullmatch(value):
            raise ValueError("格式为 HH:MM，如 08:10")
        if _minutes(value) < earliest:
            raise ValueError(f"不能早于最早办理时间 {earliest_time}，否则到期当天只会等待")
        return value
    return check


def _preview(settings):
    """Run once without submitting, as the timer would; errors are shown, not raised."""
    try:
        return execute(settings, "outside", submit=False)
    except (ConfigError, DomainError, ApiError, AuthError, BusyError, OSError) as error:
        # Arbitrary OS errors may include private paths.
        return {"action": "error", "reason": "本地文件处理失败" if isinstance(error, OSError) else str(error)}


def _configure(plate, path, ask, relogin, receiver, configured):
    settings = load_config(path)
    name = mask_plate(plate)
    say(f"\n【{name} · 填写地点】对应 App「进京信息」页；直接回车保留方括号里的当前值。")
    say("  坐标用高德（GCJ-02）经纬度，可在高德坐标拾取器 https://lbs.amap.com/tools/picker 查询。")
    application = ask_template(ask, settings.application)
    replace(settings, application={**settings.application, **application}).validate_application("outside")

    say(f"\n【{name} · 办理方式】")
    say("  本车将启用定时检查（auto_renew = true）。")
    # Enter keeps the written job's schedule, and for a vehicle set up before, its submission switch.
    weekday, clock = current_schedule(settings) or (None, _hhmm(default_start(settings)))
    weekly = ask.ask("办理方式（1 每天检查、到期自动续办；2 每周固定一天办理）", "2" if weekday else "1",
                     choice("1", "2")) == "2"
    weekday = int(ask.ask("每周几办理（1 周一 … 7 周日）", str(weekday or ""), choice(*"1234567"))) if weekly else None
    clock = ask.ask("运行时间（HH:MM）", clock, _clock(settings.earliest_time))
    default_submit = configured and settings.submission_enabled
    if default_submit:
        say("  直接回车将允许定时任务在校验通过后实际提交申请。仅预演请输入 n。")
    else:
        say("  直接回车仅预演。如需定时任务在校验通过后实际提交申请，请输入 y。")
    submission = ask.confirm("到续办时间实际提交申请（否则只校验、不提交）", default_submit)

    changes = {("vehicle", "plate"): plate, ("api", "auto_relogin"): relogin, ("renewal", "auto_renew"): True,
               ("renewal", "submission_enabled"): submission,
               **{("application", key): value for key, value in application.items()}}
    if receiver is not None and receiver != settings.feishu_open_id:
        changes[("notify", "feishu_open_id")] = receiver
    update_file(path, changes)
    settings = load_config(path)

    say(f"\n【{name} · 核验与预演】")
    preview = _preview(settings)
    line = ACTIONS.get(preview["action"], preview["action"]) + "：" + str(preview.get("reason", ""))
    if preview.get("apply_date"):
        line += f"（申请 {preview['apply_date']} 起）"
    say("  " + line)
    if preview["action"] == "preview" and submission:
        say(f"  现在可办理。若需立即提交，请运行 python3 -m jjz --config {path.name} run --permit outside --submit")
    job = render_schedule(settings, Namespace(weekday=weekday, time=clock, check_after=60, submit=submission,
                                              notify=bool(receiver)), replace=True)
    # A job loaded from the replaced file keeps its old schedule and flags until it is loaded again.
    if preview["action"] not in {"wait", "preview"}:
        say("  预演未通过，调度文件已写入。")
        if job["scheduler"] == "systemd":
            say("  经 Linux 一键部署运行时，脚本会停用这辆车的任务，不会启用。")
        say("  查明原因前请勿加载。排查后按以下命令加载：")
    elif job["scheduler"] == "systemd":
        say("  调度文件已写入。部署脚本会自动启用任务。单独运行 setup 时，请按以下命令加载。")
    else:
        say("  调度文件已写入，按以下命令加载后生效。")
    for command in load_commands(job):
        say("    " + command)
    return {"config": path.name, "vehicle": name, "submission": submission, "notify": bool(receiver),
            "preview": preview["action"], "reason": preview.get("reason", ""), "scheduler": job["scheduler"],
            "label": job["label"], "path": job["path"], "service": job.get("service"), "runs": job["runs"],
            "loaded": False}
