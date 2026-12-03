"""Opt-in frozen executable tests using loopback MQTT and fake mail/power commands.

Run with MQTT_POWER_ACTION_EXECUTABLE=/absolute/path/to/mqtt-power-action.
No installed service, real mail server or power command is used.
"""
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import threading
import unittest

EXECUTABLE = os.environ.get("MQTT_POWER_ACTION_EXECUTABLE")


@unittest.skipUnless(EXECUTABLE, "Set MQTT_POWER_ACTION_EXECUTABLE to test the built binary")
class ExecutableTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        # No Python, systemctl or sendmail available through PATH; the bundle must
        # supply Python itself. Individual tests install harmless fake commands.
        self.env = {"PATH": str(self.root), "LANG": "C.UTF-8"}

    def run_app(self, *args, env=None):
        return subprocess.run([EXECUTABLE, *args], env=env or self.env, capture_output=True, text=True, timeout=30)

    def config(self, power="none", dry_run="true", mqtt="false", port=1883, mail="false", sendmail=""):
        p = self.root / "test.cfg"
        p.write_text(f"""[server]
hostname = example-server
[power]
action = {power}
dry_run = {dry_run}
delay_before_action = 0
[mqtt]
enabled = {mqtt}
send_on_dry_run = true
host = 127.0.0.1
port = {port}
topic = test/status
connect_timeout = 3
publish_timeout = 3
[mail]
on_success = {mail}
on_failure = false
send_on_dry_run = true
backend = sendmail
to = user@example.com
[sendmail]
path = {sendmail}
""")
        return str(p)

    def fake_command(self, name):
        p = self.root / name
        p.write_text('#!/bin/sh\nprintf "%s\\n" "$*" "${LD_LIBRARY_PATH-unset}" > "$CAPTURE"\nexit 0\n')
        p.chmod(0o755)
        return str(p)

    def test_help_version_and_required_config(self):
        self.assertIn("--config", self.run_app("--help").stdout)
        result = self.run_app("--version")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "my-unattended-upgrades 0.0.3")
        self.assertEqual(self.run_app().returncode, 2)

    def test_dry_run_does_not_call_power_command(self):
        self.fake_command("systemctl")
        capture = self.root / "power-called"
        env = self.env | {"CAPTURE": str(capture)}
        result = self.run_app("-c", self.config(power="shutdown"), env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("DRY-RUN", result.stdout)
        self.assertFalse(capture.exists())

    def test_systemd_failure_never_calls_power_command(self):
        self.fake_command("systemctl")
        capture = self.root / "power-called"
        env = self.env | {"CAPTURE": str(capture), "SERVICE_RESULT": "exit-code", "EXIT_CODE": "exited", "EXIT_STATUS": "42"}
        result = self.run_app("-c", self.config(power="shutdown", dry_run="false"), env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(capture.exists())

    def test_power_and_mail_use_host_library_environment(self):
        self.fake_command("systemctl")
        mail = self.fake_command("sendmail")
        for action,mail_enabled,expected in [("reboot", "false", "reboot"), ("none", "true", "-t")]:
            capture = self.root / ("captured-" + action)
            env = self.env | {"CAPTURE": str(capture), "LD_LIBRARY_PATH": "/opt/example/lib"}
            result = self.run_app("-c", self.config(power=action, dry_run="false", mail=mail_enabled, sendmail=mail), env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(capture.read_text().splitlines(), [expected, "/opt/example/lib"])

    def test_bundled_paho_publishes_to_loopback_stub(self):
        listener = socket.socket()
        self.addCleanup(listener.close)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(10)
        packets, errors = [], []

        def exact(conn, count):
            result = b""
            while len(result) < count:
                part = conn.recv(count - len(result))
                if not part:
                    raise EOFError("MQTT peer closed early")
                result += part
            return result

        def read_packet(conn):
            header = exact(conn, 1)[0]
            length, shift = 0, 0
            while True:
                byte = exact(conn, 1)[0]
                length += (byte & 127) << shift
                if not byte & 128:
                    return header, exact(conn, length)
                shift += 7
                if shift > 21:
                    raise ValueError("Invalid MQTT length")

        def broker():
            try:
                with listener.accept()[0] as conn:
                    conn.settimeout(10)
                    header, _ = read_packet(conn)
                    if header != 0x10:
                        raise ValueError("Expected CONNECT")
                    conn.sendall(b"\x20\x02\x00\x00")
                    packets.append(read_packet(conn))
            except Exception as exc:
                errors.append(str(exc))

        thread = threading.Thread(target=broker, daemon=True)
        thread.start()
        result = self.run_app("-c", self.config(mqtt="true", port=listener.getsockname()[1]))
        thread.join(12)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        header, data = packets[0]
        self.assertEqual(header, 0x30)  # QoS 0, retain=false.
        topic_length = int.from_bytes(data[:2], "big")
        self.assertEqual(data[2:2 + topic_length], b"test/status")
        self.assertEqual(json.loads(data[2 + topic_length:])["status"], "success")


if __name__ == "__main__":
    unittest.main()
