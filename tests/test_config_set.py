import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from arkitekton import advisor, config, journal


class ConfigSetTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.dir = Path(tmp.name)

    def stored(self):
        return json.loads(config.get_global_config_path().read_text())

    def test_set_writes_a_nested_key_and_parses_json(self):
        config.set_global_value("job.worker_adapt", "false")
        self.assertIs(self.stored()["job"]["worker_adapt"], False)

    def test_set_keeps_a_plain_string(self):
        config.set_global_value("savings.baseline_model", "opus")
        self.assertEqual(self.stored()["savings"]["baseline_model"], "opus")

    def test_unknown_key_is_refused(self):
        with self.assertRaises(config.ConfigError):
            config.set_global_value("job.no_such_key", "1")
        self.assertFalse(config.get_global_config_path().exists())

    def test_value_the_schema_rejects_is_refused_and_not_written(self):
        config.set_global_value("savings.report", "off")
        with self.assertRaises(config.ConfigError):
            config.set_global_value("savings.report", "maybe")
        self.assertEqual(self.stored()["savings"]["report"], "off")

    def test_set_makes_a_backup(self):
        config.set_global_value("savings.report", "off")
        config.set_global_value("savings.report", "turn")
        self.assertTrue(config.list_config_backups())

    def test_unset_returns_to_the_default(self):
        config.set_global_value("default_model", "opus")
        self.assertTrue(config.unset_global_value("default_model"))
        self.assertNotIn("default_model", self.stored())
        self.assertFalse(config.unset_global_value("default_model"))

    def test_your_saved_default_beats_baseline_model(self):
        # Claude Code starts the saved default, so that is what arkitekton is measured against.
        config.set_global_value("savings.baseline_model", "opus")
        (self.dir / "settings.json").write_text(json.dumps({"model": "sonnet"}))
        self.assertEqual(journal._detect_baseline_model(), "sonnet")

    def test_baseline_model_is_used_when_no_default_is_saved(self):
        config.set_global_value("savings.baseline_model", "opus")
        self.assertEqual(journal._detect_baseline_model(), "opus")

    def test_the_baseline_read_at_launch_wins(self):
        (self.dir / "settings.json").write_text(json.dumps({"model": "fable"}))
        with mock.patch.dict(os.environ, {"ARKITEKTON_BASELINE": "sonnet", "ARKITEKTON_BASELINE_SOURCE": "x"}):
            self.assertEqual(journal._baseline_choice(), ("sonnet", "x"))

    def test_session_start_prints_the_baseline_and_ignores_an_inherited_one(self):
        (self.dir / "settings.json").write_text(json.dumps({"model": "fable"}))
        with mock.patch.dict(os.environ, {"ARKITEKTON_BASELINE": "haiku"}), \
                mock.patch.object(advisor.fingerprint, "detect", return_value={"tier": "sonnet", "reason": "x"}):
            fields = self.start()
        self.assertEqual(fields[0], "sonnet")
        self.assertEqual(fields[2], "fable")

    def test_settings_model_does_not_pin_when_the_project_type_has_a_signal(self):
        (self.dir / "settings.json").write_text(json.dumps({"model": "sonnet"}))
        with mock.patch.object(advisor.fingerprint, "detect", return_value={"tier": "opus", "reason": "x"}):
            model, source = self.start()[:2]
        self.assertEqual((model, source), ("opus", "auto"))

    def test_a_global_default_model_still_pins(self):
        config.set_global_value("default_model", "haiku")
        with mock.patch.object(advisor.fingerprint, "detect", return_value={"tier": "opus", "reason": "x"}):
            model, source = self.start()[:2]
        self.assertEqual((model, source), ("haiku", "global"))

    def start(self):
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            advisor.run_session_start(None)
        return out.getvalue().strip().split("\t")


if __name__ == "__main__":
    unittest.main()
