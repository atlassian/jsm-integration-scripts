import json
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch

from requests import Response


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
EXECUTORS = (
    "jec_action_executor.py",
    "jec_action_executor_for_zabbix4.py",
    "jec_action_executor_for_zabbix6.py",
    "jec_action_executor_for_zabbix7.py",
)


def response(body, status=200):
    result = Response()
    result.status_code = status
    result._content = body if isinstance(body, bytes) else json.dumps(body).encode()
    return result


class AcknowledgeTest(unittest.TestCase):
    def run_executor(self, script, acknowledgement):
        payload = {
            "alert": {"alertId": "123"},
            "action": "Acknowledge",
            "source": {"name": "JSM"},
            "user": "test",
            "password": "placeholder",
            "command_url": "https://zabbix.example.invalid/api_jsonrpc.php",
        }
        argv = [script, "--queuePayload", json.dumps(payload), "--apiKey", "test",
                "--jsmUrl", "https://jsm.example.invalid", "--logLevel", "INFO"]
        alert = response({"data": {"details": {"eventId": "42"},
                                   "report": {"acknowledgedBy": "test"}}})
        login = response({"result": "test-session"})
        with patch.object(sys, "argv", argv), patch("requests.get", return_value=alert), \
                patch("requests.post", side_effect=[login, acknowledgement]) as post, \
                self.assertLogs(level="INFO") as logs:
            runpy.run_path(str(SCRIPTS / script), run_name="__main__")
        request = json.loads(post.call_args[1]["data"])
        self.assertEqual(request["method"], "event.acknowledge")
        self.assertEqual(request["params"]["eventids"], "42")
        return "\n".join(logs.output)

    def test_updated_event_is_logged_as_success(self):
        for script in EXECUTORS:
            with self.subTest(script=script):
                logs = self.run_executor(script, response({"result": {"eventids": ["42"]}}))
                self.assertIn("Successfully executed at Zabbix.", logs)
                self.assertNotIn("Could not execute at Zabbix.", logs)

    def test_failed_acknowledgement_is_not_masked_by_successful_alert_lookup(self):
        cases = {
            "RPC error": response({"error": {"code": -32602, "message": "Invalid params"}}),
            "HTTP error": response(b"Service unavailable", 503),
            "invalid JSON": response(b"<html>proxy error</html>"),
            "unsuccessful status": response({"result": {"eventids": ["42"]}}, 500),
            "missing result": response({"id": 1}),
            "malformed result": response({"result": "ok"}),
            "malformed event IDs": response({"result": {"eventids": "42"}}),
            "no events updated": response({"result": {"eventids": []}}),
        }
        for script in EXECUTORS:
            for case, acknowledgement in cases.items():
                with self.subTest(script=script, case=case):
                    logs = self.run_executor(script, acknowledgement)
                    self.assertIn("WARNING:root:Could not execute at Zabbix.", logs)
                    self.assertNotIn("Successfully executed at Zabbix.", logs)
