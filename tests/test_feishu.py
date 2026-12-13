from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import json
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import test_vehicles as fixtures
from jjz import feishu
from jjz.api import ApiError
from jjz.cli import main
from jjz.config import ConfigError, load_config
from jjz.domain import plan


OPEN_ID = "ou_synthetic0001"
NOTIFY = f'\n[notify]\nfeishu_open_id = "{OPEN_ID}"\n'
LARK = "/opt/synthetic/bin/lark-cli"


def outcome(action, **extra):
    return {"action": action, "reason": "合成结果", "vehicle": "冀A***01", "permit": "outside", **extra}


class NotifyCase(unittest.TestCase):
    def setUp(self):
        previous_umask = os.umask(0o077)
        self.addCleanup(os.umask, previous_umask)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        auth = self.root / "secrets/authorization.txt"
        auth.parent.mkdir()
        auth.write_text("SYNTHETIC_AUTHORIZATION", encoding="utf-8")
        auth.chmod(0o600)
        self.config = self.root / "config.toml"
        self.write(fixtures.BASE + NOTIFY)
        self.calls = []
        self.replies = []  # lark-cli stdout per call; None is a failed call, missing ones succeed
        self.client = Mock()
        self.client.state.return_value = fixtures.state(fixtures.PLATE)

    def write(self, text):
        self.config.write_text(text, encoding="utf-8")
        self.config.chmod(0o600)

    def lark(self, argv, input=None, **kwargs):
        self.calls.append((argv, input))
        reply = self.replies.pop(0) if self.replies else '{\n  "ok": true\n}'
        return subprocess.CompletedProcess(argv, 1 if reply is None else 0, stdout=reply or "", stderr="")

    def run_cli(self, *args, result=None, error=None, lark=LARK):
        execute = Mock(return_value=result, side_effect=error)
        output = StringIO()
        with patch("jjz.cli.execute", execute), patch("jjz.cli.ApiClient", return_value=self.client), \
                patch("jjz.feishu.shutil.which", return_value=lark), \
                patch("jjz.feishu.subprocess.run", side_effect=self.lark), \
                redirect_stdout(output), redirect_stderr(StringIO()):
            code = main(["--config", str(self.config), "run", "--scheduled", "--permit", "outside", *args])
        # Neither the receiver nor the full plate reaches the output or the job log.
        self.assertNotIn(OPEN_ID, output.getvalue())
        self.assertNotIn(fixtures.PLATE, output.getvalue())
        return code, json.loads(output.getvalue())


class RunNotifyTests(NotifyCase):
    def test_a_submission_is_sent_as_a_card_from_the_bot(self):
        code, result = self.run_cli("--submit", "--notify",
                                    result=outcome("accepted", apply_date="2026-11-09", attempt="a" * 64))
        self.assertEqual((code, result["notify"]), (0, "sent"))
        self.assertNotIn("notify_reason", result)
        [(argv, content)] = self.calls
        self.assertEqual(argv[:7], [LARK, "im", "+messages-send", "--as", "bot", "--user-id", OPEN_ID])
        self.assertEqual(argv[7:11], ["--msg-type", "interactive", "--content", "-"])
        key = argv[argv.index("--idempotency-key") + 1]
        self.assertTrue(key.startswith("jjz-") and key.endswith("-config") and len(key) <= 45)
        card = json.loads(content)
        self.assertEqual(card["header"]["title"]["content"], "进京证办理")
        self.assertIn("六环外证申请，等待审核", card["config"]["summary"]["content"])
        self.assertIn("已提交 · 已受理", content)
        self.assertNotIn(OPEN_ID, content)
        # The card adds a fresh status query for the permit columns.
        self.client.state.assert_called_once()

    def test_different_results_in_one_minute_get_different_keys(self):
        # lark-cli sends a key once, so a reused key would swallow the second result.
        self.run_cli("--submit", "--notify", error=ApiError("接口网络请求失败或超时"))
        self.run_cli("--submit", "--notify", result=outcome("accepted", apply_date="2026-11-09"))
        keys = [argv[argv.index("--idempotency-key") + 1] for argv, _ in self.calls]
        self.assertEqual(len(set(keys)), 2)

    def test_a_wait_sends_nothing(self):
        code, result = self.run_cli("--submit", "--notify", result=outcome("wait"))
        self.assertEqual(code, 0)
        self.assertNotIn("notify", result)
        self.assertEqual(self.calls, [])
        self.client.state.assert_not_called()

    def test_runs_without_the_flag_never_notify(self):
        # Agents run the same commands without --notify and send their own cards.
        code, result = self.run_cli("--submit", result=outcome("accepted", apply_date="2026-11-09"))
        self.assertEqual(code, 0)
        self.assertNotIn("notify", result)
        self.assertEqual(self.calls, [])

    def test_a_block_keeps_its_exit_code_and_is_reported(self):
        code, result = self.run_cli("--submit", "--notify", result=outcome("blocked"))
        self.assertEqual((code, result["notify"]), (2, "sent"))
        self.assertIn("办理被拦下", self.calls[0][1])

    def test_an_error_is_reported_too(self):
        code, result = self.run_cli("--submit", "--notify", error=ApiError("接口网络请求失败或超时"))
        self.assertEqual((code, result["action"], result["notify"]), (2, "error", "sent"))
        self.assertIn("接口网络请求失败或超时", self.calls[0][1])

    def test_an_expired_credential_skips_the_status_query(self):
        self.write(fixtures.BASE.replace("auto_relogin = true", "auto_relogin = false") + NOTIFY)
        code, result = self.run_cli("--submit", "--notify", error=ApiError("凭证失效", auth_expired=True))
        self.assertEqual((code, result["category"], result["notify"]), (2, "auth_expired", "sent"))
        self.client.state.assert_not_called()
        self.assertIn("凭证已失效", self.calls[0][1])

    def test_a_failed_card_falls_back_to_text(self):
        self.replies = [None]
        code, result = self.run_cli("--submit", "--notify", result=outcome("accepted", apply_date="2026-11-09"))
        self.assertEqual((code, result["notify"]), (0, "sent_text"))
        argv, content = self.calls[1]
        self.assertEqual(argv[7:9], ["--text", "-"])
        self.assertTrue(argv[argv.index("--idempotency-key") + 1].endswith("-config-text"))
        self.assertTrue(content.startswith("【进京证办理"))

    def test_a_failed_send_never_changes_the_result(self):
        self.replies = [None, '{"ok": false}']
        code, result = self.run_cli("--submit", "--notify", result=outcome("accepted", apply_date="2026-11-09"))
        self.assertEqual((code, result["action"]), (0, "accepted"))
        self.assertEqual((result["notify"], result["notify_reason"]), ("failed", "lark-cli 发送失败"))

    def test_missing_lark_cli_or_receiver_is_reported(self):
        code, result = self.run_cli("--submit", "--notify", result=outcome("blocked"), lark=None)
        self.assertEqual((code, result["notify"], result["notify_reason"]), (2, "failed", "未找到 lark-cli"))
        self.write(fixtures.BASE)
        code, result = self.run_cli("--submit", "--notify", result=outcome("blocked"))
        self.assertEqual((result["notify"], result["notify_reason"]), ("failed", "未配置 notify.feishu_open_id"))
        self.assertEqual(self.calls, [])


class NotifySettingTests(NotifyCase):
    def test_receiver_must_be_an_open_id(self):
        self.assertEqual(load_config(self.config).feishu_open_id, OPEN_ID)
        self.write(fixtures.BASE + '\n[notify]\nfeishu_open_id = "someone@example.com"\n')
        with self.assertRaises(ConfigError):
            load_config(self.config)

    def schedule(self, which):
        output = StringIO()
        # The launchd plist is read below; tests/test_systemd.py covers Linux.
        with patch("sys.platform", "darwin"), patch("jjz.cli.shutil.which", side_effect=which.get), \
                redirect_stdout(output):
            code = main(["--config", str(self.config), "schedule", "--submit", "--notify"])
        return code, json.loads(output.getvalue())

    def test_schedule_passes_the_flag_and_a_path_that_finds_lark_cli(self):
        code, result = self.schedule({"lark-cli": LARK, "node": "/opt/node/bin/node"})
        self.assertEqual((code, result["notify"]), (0, True))
        data = plistlib.loads(Path(result["path"]).read_bytes())
        self.assertEqual(data["ProgramArguments"][-2:], ["--submit", "--notify"])
        # launchd's bare PATH would not find lark-cli or the node it runs on.
        self.assertEqual(data["EnvironmentVariables"]["PATH"],
                         "/opt/synthetic/bin:/opt/node/bin:/usr/bin:/bin:/usr/sbin:/sbin")
        self.assertNotIn(OPEN_ID, Path(result["path"]).read_text(encoding="utf-8"))

    def test_schedule_refuses_without_lark_cli_or_receiver(self):
        code, result = self.schedule({})
        self.assertEqual((code, result["action"]), (2, "error"))
        self.write(fixtures.BASE)
        code, result = self.schedule({"lark-cli": LARK})
        self.assertEqual((code, result["action"]), (2, "error"))
        self.assertFalse((self.root / "data").exists())


class CardResultTests(unittest.TestCase):
    old = {"permit": "outside", "status": "审核通过(生效中)", "start": "2026-11-02", "end": "2026-11-08"}
    pending = {"permit": "inside", "status": "审核中", "start": None, "end": None}
    next_permit = {"permit": "outside", "status": "审核通过(待生效)", "start": "2026-11-09", "end": "2026-11-15"}

    def render(self, records, run=None, submit=None, permit="outside", status_error=None):
        status = status_error or {"action": "status", "records": records, "checked_at": "2026-11-08T09:00:00+08:00"}
        args = ("apply" if submit else "check", status, run, submit, permit)
        card = feishu.card(*args)
        text = feishu.text(*args)
        summary = card["config"]["summary"]["content"]
        self.assertIn(summary, text)
        self.assertLessEqual(len(text.splitlines()), 8)
        return card["header"]["template"], summary, text

    def wait(self, records, permit="outside"):
        # The planner waits for a pending application of either type.
        raw = [{"blztmc": r["status"], "jjzzl": "01" if r["permit"] == "inside" else "02"} for r in records]
        decision = plan(raw, permit, feishu.checked_time({"checked_at": "2026-11-08T09:00:00+08:00"}))
        self.assertEqual(decision.action, "wait")
        return self.render(records, outcome("wait", reason=decision.reason, permit=permit), permit=permit)

    def test_pending_other_type_never_promotes_an_old_active_permit(self):
        for records in ([self.pending], [self.old, self.pending]):
            color, summary, text = self.wait(records)
            self.assertEqual(color, "grey")
            self.assertIn("六环内证审核中", summary)
            self.assertNotIn("六环外证申请已提交", text)
            self.assertNotIn("六环外证已审核通过", text)
            self.assertNotIn("新证生效中", text)

    def test_other_type_awaiting_start_is_not_approval_of_the_target(self):
        color, summary, _ = self.wait([self.next_permit], permit="inside")
        self.assertEqual(color, "grey")
        self.assertIn("六环外证待生效", summary)
        self.assertNotIn("六环内证已审核通过", summary)

    def test_wait_reports_the_target_awaiting_start(self):
        color, summary, text = self.wait([self.next_permit, self.old])
        self.assertEqual(color, "green")
        self.assertIn("六环外证已审核通过，11-09 至 11-15", summary)
        self.assertIn("新证待生效", text)

    def test_undated_pending_application_takes_priority_over_old_dates(self):
        color, summary, text = self.wait([self.old, dict(self.pending, permit="outside")])
        self.assertEqual(color, "blue")
        self.assertNotIn("11-02", summary)
        self.assertIn("六环外证：审核中", text)

    def test_generic_wait_does_not_prove_approval_or_submission(self):
        color, summary, text = self.render([self.old], outcome("wait", reason="已有审核中或待生效申请，等待状态更新"))
        self.assertEqual(color, "grey")
        self.assertNotIn("已审核通过", summary)
        self.assertNotIn("已提交", text)
        self.assertIn("等待状态更新", text)

    def test_new_submission_does_not_borrow_an_old_period(self):
        for action in ("approved", "accepted", "verified"):
            _, summary, text = self.render([self.old], submit=outcome(action, apply_date="2026-11-09"))
            self.assertIn("11-09", summary)
            self.assertNotIn("11-02", text)

    def test_status_refresh_failure_cannot_erase_a_submission(self):
        _, summary, text = self.render([], submit=outcome("uncertain"),
                                       status_error={"action": "error", "category": "auth_expired"})
        self.assertIn("结果不明", summary)
        self.assertNotIn("本次未办理", text)

    def test_successful_status_alone_is_a_query(self):
        for records in ([], [self.old]):
            color, _, text = self.render(records)
            self.assertEqual(color, "grey")
            self.assertIn("已查询", text)
            self.assertNotIn("办理出错", text)

    def test_check_preview_is_not_evidence_of_an_earlier_failure(self):
        _, _, text = self.render([], outcome("preview"))
        self.assertNotIn("未提交成功", text)

    def test_submit_stopped_only_by_the_switch_is_ready_not_an_app_problem(self):
        blocked = outcome("blocked", reason="配置尚未开启 submission_enabled", server_checks="passed",
                          apply_date="2026-11-09")
        status = {"action": "status", "records": [self.old], "checked_at": "2026-11-08T09:00:00+08:00"}
        args = ("apply", status, blocked, None, "outside")
        card, text = feishu.card(*args), feishu.text(*args)
        self.assertEqual(card["header"]["template"], "orange")
        self.assertIn("已可办理 11-09 起的六环外证，提交开关未开", text)
        self.assertIn("未提交 · 提交开关未开", text)
        self.assertNotIn("请到 App 核对", text)

    def test_other_blocks_still_ask_for_a_check(self):
        _, summary, text = self.render([self.old], outcome("blocked", reason="提交前校验未通过：合成原因"))
        self.assertEqual(summary, "办理被拦下，本次未提交")
        self.assertIn("请到 App 核对", text)

    def test_failed_query_alone_is_not_an_application_error(self):
        _, summary, text = self.render([], status_error={"action": "error", "reason": "接口网络请求失败或超时"})
        self.assertEqual(summary, "查询失败：接口网络请求失败或超时")
        self.assertNotIn("办理", summary)
        self.assertIn("稍后重试", text)
        _, summary, _ = self.render([], outcome("error"))
        self.assertEqual(summary, "办理出错：合成结果")


class CardModuleTests(unittest.TestCase):
    def test_pending_states_match_the_planner(self):
        from jjz import domain
        self.assertEqual(feishu.PENDING, domain.PENDING)

    def test_card_module_imports_nothing_else_from_the_package(self):
        # build_card.py may run under an older python3; only the card module itself is loaded.
        code = "import sys, jjz.feishu; print(sorted(m for m in sys.modules if m.startswith('jjz')))"
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                              cwd=Path(__file__).resolve().parents[1])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip(), "['jjz', 'jjz.feishu']")


class CardScriptTests(unittest.TestCase):
    def test_the_skill_script_builds_the_same_card_through_its_link(self):
        project = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as folder:
            status = Path(folder) / "status.json"
            status.write_text(json.dumps({"action": "status", "vehicle": "冀A***01", "records": [],
                                          "can_apply": {"outside": True, "inside": True},
                                          "inside_remaining": 8}), encoding="utf-8")
            done = subprocess.run([sys.executable, str(project / ".claude/skills/jjz-feishu-card/build_card.py"),
                                   "--mode", "check", "--status", str(status)],
                                  capture_output=True, text=True, cwd=folder, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        card = json.loads(done.stdout)
        self.assertEqual((card["schema"], card["header"]["title"]["content"]), ("2.0", "进京证办理检查"))


if __name__ == "__main__":
    unittest.main()
