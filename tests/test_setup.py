from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import json
import os
import pty
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

import test_vehicles as fixtures
from jjz import cli
from jjz.api import ApiError
from jjz.auth import AuthError
from jjz.cli import main
from jjz.config import ConfigError, load_config, rewrite_config
from jjz.credentials import validate_phone_login_settings, verify_account_authorization
from jjz.domain import DomainError
from jjz.prompt import masked_input
from jjz.setup import Prompts, phone, required, update_file
from jjz.wizard import CANCELLED, run_wizard


PLATE, OTHER = fixtures.PLATE, fixtures.OTHER
PHONE, PASSWORD = "13800000000", "SYNTHETIC_PASSWORD"
# One vehicle's template answers: a wrong purpose code is asked again, Enter takes the district name.
TEMPLATE = ("99", "01,03", "003", "", "合成目的地", "116.4,39.9", "0", "00001", "合成道路", "116.1,39.8",
            "116.2,39.7")
SAME_TEMPLATE = ("",) * 10  # Enter keeps every value copied from the previous vehicle


class MaskedInputTests(unittest.TestCase):
    def type_keys(self, keys):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        errors = StringIO()

        def typist():
            # Keys typed before the prompt are discarded, so wait for it like a person would.
            deadline = time.monotonic() + 5
            while "密码: " not in errors.getvalue() and time.monotonic() < deadline:
                time.sleep(0.01)
            os.write(master, keys.encode("utf-8"))
        thread = threading.Thread(target=typist, daemon=True)
        thread.start()
        try:
            with open(slave, encoding="utf-8", closefd=False) as stdin, patch("sys.stdin", stdin), \
                    redirect_stderr(errors):
                value = masked_input("密码: ")
        finally:
            thread.join(5)
        return value, errors.getvalue()

    def test_each_character_shows_as_a_star_and_backspace_removes_one(self):
        value, shown = self.type_keys("ab\x7fc密\n")
        self.assertEqual(value, "ac密")
        self.assertEqual(shown, "密码: **\b \b**\n")

    def test_ctrl_u_clears_the_line(self):
        value, shown = self.type_keys("wrong\x15ok\r")
        self.assertEqual(value, "ok")
        self.assertNotIn("wrong", shown)

    def test_ctrl_d_on_an_empty_line_cancels(self):
        with self.assertRaises(EOFError):
            self.type_keys("\x04")

    def test_without_a_terminal_getpass_reads_the_line(self):
        with patch("sys.stdin", StringIO("")), patch("jjz.prompt.getpass", return_value="value") as getpass:
            self.assertEqual(masked_input("密码: "), "value")
        getpass.assert_called_once_with("密码: ")


class SecretPromptTests(unittest.TestCase):
    def test_a_password_keeps_its_leading_and_trailing_spaces(self):
        ask = Prompts(None, lambda prompt: "  SYNTHETIC  ")
        self.assertEqual(ask.ask_secret("密码", required), "  SYNTHETIC  ")

    def test_a_phone_number_drops_the_spaces_around_it(self):
        ask = Prompts(None, lambda prompt: f" {PHONE} ")
        self.assertEqual(ask.ask_secret("手机号", phone), PHONE)


class LoadCommandTests(unittest.TestCase):
    def test_a_launchd_job_is_booted_out_then_bootstrapped(self):
        job = {"scheduler": "launchd", "label": "local.jjz.renew.config",
               "path": "/tmp/jjz data/local.jjz.renew.config.plist"}
        self.assertEqual(cli.load_commands(job), [
            'launchctl bootout "gui/$(id -u)/local.jjz.renew.config"  # 已加载过时先停止',
            "launchctl bootstrap \"gui/$(id -u)\" '/tmp/jjz data/local.jjz.renew.config.plist'"])

    def test_systemd_units_are_disabled_then_linked_and_enabled(self):
        job = {"scheduler": "systemd", "label": "jjz-renew-config",
               "service": "/srv/jjz/data/jjz-renew-config.service", "path": "/srv/jjz/data/jjz-renew-config.timer"}
        self.assertEqual(cli.load_commands(job), [
            "systemctl --user disable --now jjz-renew-config.timer  # 已启用过时先停用",
            "systemctl --user link /srv/jjz/data/jjz-renew-config.service",
            "systemctl --user enable --now /srv/jjz/data/jjz-renew-config.timer"])


class RewriteCommentTests(unittest.TestCase):
    def test_changed_values_keep_their_trailing_comments(self):
        # A # inside the old string is part of the value, not the start of the comment.
        text = '[a]\nk = "x # y" # 说明\nn = 1\n'
        self.assertEqual(rewrite_config(text, {("a", "k"): "z", ("a", "n"): 2}), '[a]\nk = "z" # 说明\nn = 2\n')


class AccountLoginTests(unittest.TestCase):
    def test_a_first_login_is_checked_against_the_account_without_a_plate(self):
        settings = load_config(Path(__file__).resolve().parents[1] / "jjz/config.example.toml")
        client = Mock()
        client.state.return_value = fixtures.state(PLATE, OTHER)
        response = verify_account_authorization(settings, "SYNTHETIC", client_factory=lambda *a, **k: client)
        self.assertEqual(response, fixtures.state(PLATE, OTHER))
        client.state.return_value = {"code": 200, "data": {"bzclxx": [{"hphm": ""}]}}
        with self.assertRaises(DomainError):
            verify_account_authorization(settings, "SYNTHETIC", client_factory=lambda *a, **k: client)


class WizardTests(unittest.TestCase):
    def setUp(self):
        previous_umask = os.umask(0o077)
        self.addCleanup(os.umask, previous_umask)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.config = self.root / "config.toml"
        with redirect_stdout(StringIO()):
            self.assertEqual(main(["--config", str(self.config), "init"]), 0)
        self.prompts, self.secret_prompts = [], []
        self.client = Mock()
        self.login = Mock(return_value={"action": "business_login_verified"})
        self.preview = Mock(return_value={"action": "wait", "reason": "未到续办日"})

    def wizard(self, lines, secrets=(), states=(), lark=None, platform="linux"):
        """Answer the prompts in order; running out of answers is an end of input."""
        lines, secrets = list(lines), list(secrets)

        def read(prompt):
            self.prompts.append(prompt)
            if not lines:
                raise EOFError
            return lines.pop(0)

        def secret(prompt):
            self.secret_prompts.append(prompt)
            return secrets.pop(0)
        self.client.state.side_effect = list(states)
        errors = StringIO()
        with patch("jjz.wizard.ApiClient", return_value=self.client), \
                patch("jjz.wizard.interactive_login", self.login), patch("jjz.wizard.execute", self.preview), \
                patch("jjz.wizard.shutil.which", return_value=lark), patch("sys.platform", platform), \
                redirect_stderr(errors):
            try:
                return run_wizard(load_config(self.config), read=read, secret=secret)
            finally:
                self.said = errors.getvalue()
                self.assertEqual(secrets, [], "every secret answer was asked for")

    def test_first_deployment_logs_in_then_sets_up_each_picked_vehicle(self):
        expired = ApiError("凭证失效", auth_expired=True)
        result = self.wizard(
            ["y", "1 2", *TEMPLATE, "2", "7", "07:00", "", "y", *SAME_TEMPLATE, "1", "", ""],
            secrets=[PHONE, PASSWORD], states=[expired, fixtures.state(PLATE, OTHER)])
        self.login.assert_called_once()
        self.assertEqual(self.login.call_args.args[1:], ("password",))
        self.assertEqual(self.login.call_args.kwargs,
                         {"save": True, "account": True, "phone": PHONE, "password": PASSWORD})
        self.assertEqual(self.secret_prompts, ["登录手机号: ", "京通登录密码: "])
        first, second = load_config(self.config), load_config(self.root / "config-car2.toml")
        self.assertEqual(first.read_login(), (PHONE, PASSWORD))
        self.assertEqual((first.plate, first.auto_renew, first.submission_enabled, first.auto_relogin),
                         (PLATE, True, True, True))
        self.assertEqual((second.plate, second.auto_renew, second.submission_enabled, second.auto_relogin),
                         (OTHER, True, False, True))
        self.assertEqual(second.data_dir, self.root / "data/car2")
        # The second vehicle copied the first one's answers.
        self.assertEqual(second.application, first.application)
        self.assertEqual((first.application["jjmdmc"], first.application["area"]), ("自驾旅游,探亲访友", "朝阳区"))
        first.validate_application("outside")
        # A time before earliest_time is asked again; Enter then takes the default.
        self.assertIn("不能早于最早办理时间 08:00", self.said)
        timer = (self.root / "data/jjz-renew-config.timer").read_text(encoding="utf-8")
        self.assertIn("OnCalendar=Sun *-*-* 08:10:00\nOnCalendar=Sun *-*-* 09:10:00\n", timer)
        self.assertIn("OnCalendar=*-*-* 08:10:00\n", (self.root / "data/car2/jjz-renew-config-car2.timer")
                      .read_text(encoding="utf-8"))
        self.assertIn('"--submit"', (self.root / "data/jjz-renew-config.service").read_text(encoding="utf-8"))
        self.assertNotIn('"--submit"', (self.root / "data/car2/jjz-renew-config-car2.service").read_text(encoding="utf-8"))
        self.assertEqual([(v["config"], v["vehicle"], v["submission"], v["preview"], v["label"])
                          for v in result["vehicles"]],
                         [("config.toml", "冀A***01", True, "wait", "jjz-renew-config"),
                          ("config-car2.toml", "冀B***02", False, "wait", "jjz-renew-config-car2")])
        self.assertTrue(result["auto_relogin"])
        for value in (PHONE, PASSWORD, PLATE, OTHER):
            self.assertNotIn(value, self.said + "".join(self.prompts) + json.dumps(result, ensure_ascii=False))

    def test_a_working_credential_skips_the_login(self):
        result = self.wizard(["", "", *TEMPLATE, "", "", ""], states=self.one_vehicle())
        self.login.assert_not_called()
        self.assertEqual(self.secret_prompts, [])
        self.assertFalse(result["auto_relogin"])
        self.assertIn("未保存密码", self.said)
        settings = load_config(self.config)
        self.assertEqual(settings.plate, PLATE)

    def test_enter_on_a_new_vehicle_only_schedules_previews(self):
        result = self.wizard(["", "", *TEMPLATE, "", "", ""], states=self.one_vehicle())
        settings = load_config(self.config)
        self.assertTrue(settings.auto_renew)
        self.assertFalse(settings.submission_enabled)
        self.assertFalse(result["vehicles"][0]["submission"])
        self.assertNotIn("--submit", self.unit("service"))
        self.assertIn("直接回车仅预演", self.said)

    def test_enter_keeps_an_existing_vehicles_explicit_opt_in(self):
        self.wizard(["", "", *TEMPLATE, "", "", "y"], states=self.one_vehicle())
        result = self.wizard(["", "", *SAME_TEMPLATE, "", "", ""], states=self.one_vehicle())
        self.assertTrue(load_config(self.config).submission_enabled)
        self.assertTrue(result["vehicles"][0]["submission"])
        self.assertIn('"--submit"', self.unit("service"))
        self.assertIn("直接回车将允许定时任务", self.said)

    def test_failed_preview_is_distinct_from_saving_the_schedule(self):
        for action in ("blocked", "error"):
            with self.subTest(action=action):
                self.preview.return_value = {"action": action, "reason": "合成原因"}
                result = self.wizard(["", "", *TEMPLATE, "", "", "n"], states=self.one_vehicle())
                self.assertIn("预演未通过", self.said)
                self.assertIn("合成原因", self.said)
                self.assertIn("一键部署运行时，脚本会停用这辆车的任务", self.said)
                # The load commands come only after the advice to look into the failure first.
                warning = self.said.index("查明原因前请勿加载。排查后按以下命令加载")
                self.assertLess(warning, self.said.index("systemctl --user link"))
                self.assertEqual(result["vehicles"][0]["preview"], action)
                self.assertFalse(result["vehicles"][0]["loaded"])

    def test_mac_failed_preview_warns_before_loading_without_linux_advice(self):
        for action in ("blocked", "error"):
            with self.subTest(action=action):
                self.preview.return_value = {"action": action, "reason": "合成原因"}
                result = self.wizard(["", "", *TEMPLATE, "", "", ""], states=self.one_vehicle(), platform="darwin")
                job = result["vehicles"][0]
                self.assertEqual(job["scheduler"], "launchd")
                self.assertTrue(Path(job["path"]).is_file())
                self.assertFalse(job["loaded"])
                self.assertIn("预演未通过", self.said)
                warning = self.said.index("查明原因前请勿加载。排查后按以下命令加载")
                self.assertLess(warning, self.said.index("launchctl bootstrap"))
                self.assertNotIn("Linux", self.said)
                self.assertNotIn("一键部署", self.said)

    def one_vehicle(self):
        return [fixtures.state(PLATE), fixtures.state(PLATE)]

    def unit(self, suffix):
        return (self.root / ("data/jjz-renew-config." + suffix)).read_text(encoding="utf-8")

    def test_declining_submission_schedules_a_job_that_only_previews(self):
        self.wizard(["", "", *TEMPLATE, "", "", "n"], states=self.one_vehicle())
        self.assertFalse(load_config(self.config).submission_enabled)
        self.assertNotIn("--submit", self.unit("service"))

    def test_running_again_keeps_the_schedule_and_the_submission_switch(self):
        self.wizard(["", "", *TEMPLATE, "2", "7", "09:00", "n"], states=self.one_vehicle())
        self.wizard(["", "", *SAME_TEMPLATE, "", "", "", ""], states=self.one_vehicle())
        self.assertIn("OnCalendar=Sun *-*-* 09:00:00\nOnCalendar=Sun *-*-* 10:00:00\n", self.unit("timer"))
        self.assertFalse(load_config(self.config).submission_enabled)

    def test_the_written_job_comes_with_the_commands_that_load_it(self):
        result = self.wizard(["", "", *TEMPLATE, "", "", ""], states=self.one_vehicle())
        self.assertIs(result["vehicles"][0]["loaded"], False)
        self.assertIn(f"systemctl --user link {self.root / 'data/jjz-renew-config.service'}\n", self.said)
        self.assertIn(f"systemctl --user enable --now {self.root / 'data/jjz-renew-config.timer'}\n", self.said)

    def test_without_lark_cli_the_saved_receiver_is_kept(self):
        update_file(self.config, {("notify", "feishu_open_id"): "ou_synthetic0001"})
        self.wizard(["", "", *TEMPLATE, "", "", ""], states=self.one_vehicle())
        self.assertEqual(load_config(self.config).feishu_open_id, "ou_synthetic0001")
        self.assertNotIn("--notify", self.unit("service"))

    def test_enter_keeps_the_receiver_and_the_job_notifies(self):
        update_file(self.config, {("notify", "feishu_open_id"): "ou_synthetic0001"})
        self.wizard(["", "", "", *TEMPLATE, "", "", ""], states=self.one_vehicle(), lark="/opt/lark/bin/lark-cli")
        self.assertEqual(load_config(self.config).feishu_open_id, "ou_synthetic0001")
        self.assertIn('"--notify"', self.unit("service"))

    def test_a_dash_stops_the_notifications(self):
        update_file(self.config, {("notify", "feishu_open_id"): "ou_synthetic0001"})
        self.wizard(["", "", "-", *TEMPLATE, "", "", ""], states=self.one_vehicle(), lark="/opt/lark/bin/lark-cli")
        self.assertEqual(load_config(self.config).feishu_open_id, "")
        self.assertNotIn("--notify", self.unit("service"))

    def test_a_saved_password_that_just_failed_is_not_the_default_for_relogin(self):
        (self.root / "secrets/login.toml").write_text(
            f'[login]\nphone = "{PHONE}"\npassword = "{PASSWORD}"\n', encoding="utf-8")
        self.login.side_effect = [AuthError("账号或密码错误"), {"action": "business_login_verified"}]
        expired = ApiError("凭证失效", auth_expired=True)
        result = self.wizard(["", "2", "", "", *TEMPLATE, "", "", ""], secrets=[PHONE],
                             states=[expired, fixtures.state(PLATE)])
        self.assertIn("凭证失效时用已保存的手机号和密码自动重新登录（y/n） [n]: ", self.prompts)
        self.assertFalse(result["auto_relogin"])

    def test_an_empty_plate_is_filled_in_like_a_fresh_config(self):
        update_file(self.config, {("vehicle", "plate"): ""})

        def login(settings, *args, **kwargs):
            # The real login refuses settings it cannot query the account with.
            validate_phone_login_settings(settings, require_plate=False)
            return {"action": "business_login_verified"}
        self.login.side_effect = login
        expired = ApiError("凭证失效", auth_expired=True)
        self.wizard(["n", "", *TEMPLATE, "", "", ""], secrets=[PHONE, PASSWORD],
                    states=[expired, fixtures.state(PLATE)])
        self.assertEqual(load_config(self.config).plate, PLATE)

    def test_the_same_vehicle_cannot_be_picked_twice(self):
        with self.assertRaisesRegex(ConfigError, CANCELLED):
            self.wizard(["", "1 01"], states=[fixtures.state(PLATE, OTHER), fixtures.state(PLATE, OTHER)])
        self.assertIn("请填 1 到 2 的编号", self.said)

    def test_a_config_that_cannot_be_read_stops_the_wizard(self):
        # It may already cover the picked vehicle, so a second config is never guessed.
        (self.root / "config-car2.toml").write_text("not toml [", encoding="utf-8")
        with self.assertRaisesRegex(ConfigError, "config-car2.toml"):
            self.wizard(["", "1"], states=self.one_vehicle())

    def test_a_failed_login_can_switch_to_sms_and_stopping_keeps_the_credential(self):
        self.login.side_effect = [AuthError("账号或密码错误"), {"action": "business_login_verified"}]
        expired = ApiError("凭证失效", auth_expired=True)
        with self.assertRaisesRegex(ConfigError, CANCELLED):
            self.wizard(["2"], secrets=[PHONE, PASSWORD], states=[expired, fixtures.state(PLATE)])
        settings = load_config(self.config)
        self.assertEqual(self.login.call_args_list[1].args[1:], ("sms",))
        self.assertEqual(self.login.call_args_list[1].kwargs,
                         {"save": True, "account": True, "phone": PHONE, "password": None})
        self.assertIn("登录未成功：账号或密码错误", self.said)
        # The phone and password from an SMS login are not saved for relogin.
        self.assertEqual(settings.read_login(), ("", ""))

    def test_bind_in_the_app_then_refresh_the_list(self):
        empty = {"code": 200, "data": {"bzclxx": []}}
        with self.assertRaisesRegex(ConfigError, CANCELLED):
            self.wizard(["", "1", "r"], states=[empty, empty, fixtures.state(PLATE)])
        self.assertIn("账号下还没有车辆", self.said)
        self.assertEqual(self.client.state.call_count, 3)
        self.assertIn("选择车辆编号（多个用空格分隔） [1]: ", self.prompts)

    def test_the_existing_launchd_job_gives_the_schedule_defaults(self):
        settings = load_config(self.config)
        with patch("sys.platform", "darwin"):
            self.assertIsNone(cli.current_schedule(settings))
            with redirect_stdout(StringIO()):
                self.assertEqual(main(["--config", str(self.config), "schedule", "--weekday", "7",
                                       "--time", "09:00"]), 0)
            self.assertEqual(cli.current_schedule(settings), (7, "09:00"))

    def test_command_needs_a_terminal(self):
        output = StringIO()
        with patch("sys.stdin.isatty", return_value=False), redirect_stdout(output):
            self.assertEqual(main(["--config", str(self.config), "setup"]), 2)
        self.assertEqual(json.loads(output.getvalue())["action"], "error")


if __name__ == "__main__":
    unittest.main()
