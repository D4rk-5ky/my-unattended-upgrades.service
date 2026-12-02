"""Check frozen subprocess isolation and informational CLI behavior without side effects."""
import contextlib
import io
import os
import unittest
from email.message import EmailMessage
from unittest import mock

from test_mqtt_power_action import BASE_CONFIG, config_from_text, module


class FrozenSupportTests(unittest.TestCase):
    def test_version_needs_no_config_or_external_work(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), mock.patch.object(module, "load_config") as load:
            with self.assertRaises(SystemExit) as caught:
                module.main(["--version"])
        self.assertEqual(caught.exception.code, 0)
        self.assertEqual(output.getvalue().strip(), "my-unattended-upgrades 0.0.3")
        load.assert_not_called()

    def test_source_keeps_normal_environment_inheritance(self):
        with mock.patch.object(module.sys, "frozen", False, create=True):
            self.assertIsNone(module.system_command_env())

    def test_frozen_restores_original_library_path_without_mutating_process(self):
        original = {"LD_LIBRARY_PATH": "/tmp/bundle", "LD_LIBRARY_PATH_ORIG": "/opt/example/lib", "PATH": "/usr/bin"}
        with mock.patch.object(module.sys, "frozen", True, create=True), mock.patch.object(module.sys, "platform", "linux"), mock.patch.dict(os.environ, original, clear=True):
            env = module.system_command_env()
            self.assertEqual(env["LD_LIBRARY_PATH"], "/opt/example/lib")
            self.assertNotIn("LD_LIBRARY_PATH_ORIG", env)
            self.assertEqual(env["PATH"], "/usr/bin")
            self.assertEqual(dict(os.environ), original)

    def test_frozen_drops_bundle_path_without_original(self):
        with mock.patch.object(module.sys, "frozen", True, create=True), mock.patch.object(module.sys, "platform", "linux"), mock.patch.dict(os.environ, {"LD_LIBRARY_PATH": "/tmp/bundle"}, clear=True):
            self.assertNotIn("LD_LIBRARY_PATH", module.system_command_env())

    def test_sendmail_and_power_receive_clean_environment(self):
        cfg = config_from_text(BASE_CONFIG.replace("action = none", "action = reboot").replace("dry_run = true", "dry_run = false"))
        clean = {"PATH": "/usr/bin"}
        with mock.patch.object(module, "system_command_env", return_value=clean), mock.patch.object(module, "find_sendmail", return_value="/usr/sbin/sendmail"), mock.patch.object(module.subprocess, "run") as run:
            self.assertTrue(module.send_mail_sendmail(cfg, EmailMessage(), "success"))
            self.assertEqual(run.call_args.kwargs["env"], clean)
            module.run_power_action(cfg)
            run.assert_called_with(["systemctl", "reboot"], check=True, env=clean)


if __name__ == "__main__":
    unittest.main()
