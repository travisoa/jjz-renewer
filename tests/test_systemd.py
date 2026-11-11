from argparse import Namespace
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from jjz.cli import main, render_schedule
from jjz.config import load_config


PROJECT = Path(__file__).resolve().parents[1]
SCRIPT = PROJECT / "scripts/deploy-linux.sh"


class SystemdScheduleTests(unittest.TestCase):
    def setUp(self):
        previous_umask = os.umask(0o077)
        self.addCleanup(os.umask, previous_umask)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        # A space and a percent sign in the path must survive systemd's word splitting and specifiers.
        self.root = Path(temporary.name).resolve() / "jjz 50%"
        self.root.mkdir()
        self.config = self.root / "config.toml"
        self.config.write_text('[storage]\ndata_dir = "data"\n[notify]\nfeishu_open_id = "ou_synthetic0001"\n',
                               encoding="utf-8")

    def schedule(self, *args, which=None):
        output = StringIO()
        with patch("sys.platform", "linux"), patch("jjz.cli.shutil.which", side_effect=(which or {}).get), \
                redirect_stdout(output):
            code = main(["--config", str(self.config), "schedule", *args])
        return code, json.loads(output.getvalue())

    def units(self, result):
        return Path(result["service"]).read_text(encoding="utf-8"), Path(result["path"]).read_text(encoding="utf-8")

    def test_daily_service_and_timer_are_written_next_to_the_data(self):
        code, result = self.schedule()
        self.assertEqual((code, result["scheduler"], result["label"]), (0, "systemd", "jjz-renew-config"))
        self.assertEqual((result["service"], result["path"]),
                         (str(self.root / "data/jjz-renew-config.service"), str(self.root / "data/jjz-renew-config.timer")))
        for path in (result["service"], result["path"]):
            self.assertEqual(Path(path).stat().st_mode & 0o777, 0o600)
        service, timer = self.units(result)
        config = str(self.config).replace("%", "%%")
        self.assertIn(f'ExecStart="{sys.executable}" "-m" "jjz" "--config" "{config}" '
                      '"run" "--scheduled" "--permit" "outside"\n', service)
        self.assertIn(f"WorkingDirectory={str(PROJECT).replace('%', '%%')}\n", service)
        self.assertIn('Environment="PYTHONUNBUFFERED=1" "PYTHONUTF8=1"\n', service)
        self.assertIn("UMask=0077\n", service)
        # Without --weekday the timer fires daily, a margin past the default earliest_time.
        self.assertIn("[Timer]\nOnCalendar=*-*-* 08:10:00\nPersistent=true\n", timer)
        self.assertIn("WantedBy=timers.target", timer)
        self.assertFalse(list(self.root.glob("data/*.plist")))

    def test_weekly_runs_become_two_calendars_on_one_timer(self):
        code, result = self.schedule("--submit", "--weekday", "7", "--time", "23:30")
        self.assertEqual(code, 0)
        service, timer = self.units(result)
        self.assertIn('"outside" "--submit"\n', service)
        self.assertIn("OnCalendar=Sun *-*-* 23:30:00\nOnCalendar=Mon *-*-* 00:30:00\n", timer)

    def test_notify_passes_the_flag_and_a_path_that_finds_lark_cli(self):
        code, result = self.schedule("--notify", which={"lark-cli": "/opt/lark/bin/lark-cli",
                                                        "node": "/opt/node/bin/node"})
        self.assertEqual(code, 0)
        service, _ = self.units(result)
        self.assertIn('"outside" "--notify"\n', service)
        self.assertIn('"PATH=/opt/lark/bin:/opt/node/bin:/usr/bin:/bin:/usr/sbin:/sbin"', service)
        self.assertNotIn("ou_synthetic0001", service)

    def test_setup_replaces_the_units_in_place(self):
        self.schedule()
        settings = load_config(self.config)
        args = Namespace(weekday=7, time="09:00", check_after=60, submit=True, notify=False)
        with patch("sys.platform", "linux"):
            result = render_schedule(settings, args, replace=True)
        _, timer = self.units(result)
        self.assertIn("OnCalendar=Sun *-*-* 09:00:00\nOnCalendar=Sun *-*-* 10:00:00\n", timer)
        self.assertEqual(Path(result["path"]).stat().st_mode & 0o777, 0o600)

    def test_existing_units_are_never_replaced(self):
        (self.root / "data").mkdir()
        (self.root / "data/jjz-renew-config.timer").write_text("old", encoding="utf-8")
        code, result = self.schedule()
        self.assertEqual((code, result["action"]), (2, "error"))
        self.assertFalse((self.root / "data/jjz-renew-config.service").exists())
        self.assertEqual((self.root / "data/jjz-renew-config.timer").read_text(encoding="utf-8"), "old")


@unittest.skipUnless(shutil.which("bash"), "bash is not installed")
class DeployScriptTests(unittest.TestCase):
    def test_script_parses_and_prints_its_usage(self):
        self.assertEqual(subprocess.run(["bash", "-n", str(SCRIPT)]).returncode, 0)
        self.assertTrue(os.access(SCRIPT, os.X_OK))
        done = subprocess.run([str(SCRIPT), "--help"], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0)
        self.assertIn("用法：bash <(curl -fsSL", done.stdout)

    def test_piped_script_without_a_terminal_stops_before_doing_anything(self):
        # A new session has no controlling terminal, so the run ends at the terminal check.
        with SCRIPT.open("rb") as script:
            done = subprocess.run(["bash"], stdin=script, capture_output=True, text=True, timeout=30,
                                  start_new_session=True)
        self.assertEqual(done.returncode, 1)
        self.assertIn("请在交互式终端运行本脚本", done.stderr)
        self.assertEqual(done.stdout, "")


if __name__ == "__main__":
    unittest.main()
