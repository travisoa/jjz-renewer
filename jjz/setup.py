"""Prompts, checks and config writing shared by the setup wizard.

They are answered in a terminal. Configs keep their comments, private files stay 0600 and
are replaced atomically, and nothing typed in secret is printed back.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from pathlib import Path
import re
import sys

from .config import IN_BEIJING_FIELDS, ROAD_FIELDS, ConfigError, rewrite_config
from .storage import replace_file


# Code tables of the official "进京信息" page, as listed in config.example.toml.
PURPOSES = {"01": "自驾旅游", "02": "看病就医", "03": "探亲访友", "04": "学习培训", "05": "公务差旅", "06": "其它"}
DISTRICTS = {"001": "东城区", "002": "西城区", "003": "朝阳区", "004": "丰台区", "005": "石景山区",
             "006": "海淀区", "007": "门头沟区", "008": "房山区", "009": "通州区", "010": "顺义区",
             "011": "昌平区", "012": "大兴区", "013": "怀柔区", "014": "平谷区", "015": "密云区",
             "016": "延庆区", "017": "开发区"}


def say(text):
    print(text, file=sys.stderr)


def read_line(prompt):
    sys.stderr.write(prompt)  # stdout carries only the final JSON line
    sys.stderr.flush()
    value = sys.stdin.readline()
    if not value:
        raise EOFError
    return value.strip()


def required(value):
    if not value:
        raise ValueError("不能为空")
    return value


def purposes(value):
    codes = [code.strip() for code in value.replace("，", ",").split(",") if code.strip()]
    if not codes or len(set(codes)) != len(codes) or any(code not in PURPOSES for code in codes):
        raise ValueError("请填上面列出的两位代码，多选用逗号分隔")
    return codes


def district(value):
    if value not in DISTRICTS:
        raise ValueError("请填上面列出的三位代码")
    return value


def coordinates(value):
    parts = [part.strip() for part in value.replace("，", ",").split(",")]
    try:
        longitude, latitude = (Decimal(part) for part in parts)
        if longitude.is_finite() and latitude.is_finite() and abs(longitude) <= 180 and abs(latitude) <= 90:
            return parts
    except (InvalidOperation, ValueError):
        pass
    raise ValueError("格式为 经度,纬度（高德 GCJ-02），用逗号分隔")


def phone(value):
    value = value.strip()
    if not re.fullmatch(r"1\d{10}", value):
        raise ValueError("手机号须为 11 位数字")
    return value


def choice(*options):
    def check(value):
        if value not in options:
            raise ValueError("请填 " + " 或 ".join(options))
        return value
    return check


def open_id(value):
    if value == "-":
        return ""  # Enter keeps a saved receiver, so a dash is what clears it
    if value and not re.fullmatch(r"ou_[0-9A-Za-z]+", value):
        raise ValueError("open_id 以 ou_ 开头，不发通知填 -")
    return value


class Prompts:
    def __init__(self, read, secret):
        self.read, self.secret = read, secret

    def ask(self, label, default, check):
        hint = f" [{default}]" if default else ""
        while True:
            try:
                return check(self.read(f"{label}{hint}: ") or default)
            except ValueError as error:
                say(f"  {error}")

    def ask_secret(self, label, check):
        while True:
            try:
                # Not stripped here: a password may begin or end with a space.
                return check(self.secret(f"{label}: "))
            except ValueError as error:
                say(f"  {error}")

    def confirm(self, label, default):
        answers = {"y": True, "yes": True, "是": True, "n": False, "no": False, "否": False}

        def check(value):
            if value.lower() not in answers:
                raise ValueError("请填 y 或 n")
            return answers[value.lower()]
        return self.ask(f"{label}（y/n）", "y" if default else "n", check)


def _pair(application, longitude, latitude):
    values = application.get(longitude, ""), application.get(latitude, "")
    return ",".join(values) if all(values) else ""


def update_file(path: Path, changes: dict, base: str | None = None):
    """Set {(table, key): value} in a TOML file, keeping its comments."""
    text = path.read_text(encoding="utf-8") if base is None else base
    try:
        updated = rewrite_config(text, changes)
    except ConfigError:
        raise ConfigError(f"无法按 {path.name} 现有的格式自动写入，请手动编辑") from None
    replace_file(path, updated.encode("utf-8"))


def ask_template(ask, current):
    """Ask for the outside permit template of the official "进京信息" page; Enter keeps a value."""
    say("进京目的：" + "  ".join(f"{code} {name}" for code, name in PURPOSES.items()))
    codes = ask.ask("进京目的代码（多选用逗号分隔）", current.get("jjmd", ""), purposes)
    say("目的地区县：" + "  ".join(f"{code} {name}" for code, name in DISTRICTS.items()))
    code = ask.ask("目的地区县代码", current.get("jjdq", ""), district)
    area = current.get("area") if code == current.get("jjdq") and current.get("area") else DISTRICTS[code]
    application = {"jjmd": ",".join(codes), "jjmdmc": ",".join(PURPOSES[c] for c in codes), "jjdq": code,
                   "area": ask.ask("目的地区县名称（与 App 显示一致）", area, required),
                   "xxdz": ask.ask("目的地详细地址", current.get("xxdz", ""), required)}
    application["jjdzgdjd"], application["jjdzgdwd"] = ask.ask(
        "目的地坐标（经度,纬度）", _pair(current, "jjdzgdjd", "jjdzgdwd"), coordinates)
    application["sfzj"] = ask.ask("申请时车辆是否已在京（1 在京，0 不在京）", current.get("sfzj", ""), choice("1", "0"))
    # The official page sends either the in-Beijing address or the entry road, never both.
    if application["sfzj"] == "1":
        application["zjxxdz"] = ask.ask("在京详细地址", current.get("zjxxdz", ""), required)
        application["zjxxdzgdjd"], application["zjxxdzgdwd"] = ask.ask(
            "在京地址坐标（经度,纬度）", _pair(current, "zjxxdzgdjd", "zjxxdzgdwd"), coordinates)
        application.update(dict.fromkeys(ROAD_FIELDS, ""))
    else:
        application["jjlk"] = ask.ask("进京道路代码（与 App 一致）", current.get("jjlk", ""), required)
        application["jjlkmc"] = ask.ask("进京道路名称（与 App 显示一致）", current.get("jjlkmc", ""), required)
        application["jjlkgdjd"], application["jjlkgdwd"] = ask.ask(
            "进京道路坐标（经度,纬度）", _pair(current, "jjlkgdjd", "jjlkgdwd"), coordinates)
        application.update(dict.fromkeys(IN_BEIJING_FIELDS, ""))
    application["sqdzgdjd"], application["sqdzgdwd"] = ask.ask(
        "提交申请时所在位置坐标（经度,纬度）", _pair(current, "sqdzgdjd", "sqdzgdwd"), coordinates)
    if not isinstance(current.get("txrxx"), list):
        application["txrxx"] = []
    return application
