import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parent.parent / ".claude" / "hooks" / "save-response.sh"


@unittest.skipUnless(HOOK.is_file(), "save-response.sh is in the dev repo only")
class SaveResponseHookTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project = Path(self.tmp.name) / "project"
        venv_bin = self.project / ".venv" / "bin"
        venv_bin.mkdir(parents=True)
        (venv_bin / "python").symlink_to(sys.executable)
        self.transcript = Path(self.tmp.name) / "transcript.jsonl"

    def run_hook(self, entries):
        self.transcript.write_text("".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")
        payload = {"last_assistant_message": "the reply", "transcript_path": str(self.transcript)}
        subprocess.run(
            ["bash", str(HOOK)],
            input=json.dumps(payload),
            text=True,
            check=True,
            env={**os.environ, "CLAUDE_PROJECT_DIR": str(self.project)},
        )
        return sorted((self.project / "responses").glob("*.txt"))

    def test_prompt_far_before_the_end_of_a_long_turn_is_still_saved(self):
        tool_result = {"message": {"role": "user", "content": [{"type": "tool_result", "content": "x" * 4000}]}}
        entries = [{"message": {"role": "user", "content": "read your drop file"}}] + [tool_result] * 60

        saved = self.run_hook(entries)

        self.assertEqual(len(saved), 1)
        self.assertEqual(
            saved[0].read_text(encoding="utf-8"),
            "=== QUERY ===\nread your drop file\n\n=== RESPONSE ===\nthe reply\n",
        )

    def test_latest_prompt_wins(self):
        entries = [
            {"message": {"role": "user", "content": "first prompt"}},
            {"message": {"role": "user", "content": [{"type": "text", "text": "second prompt"}]}},
        ]

        saved = self.run_hook(entries)

        self.assertEqual(len(saved), 1)
        self.assertIn("=== QUERY ===\nsecond prompt\n", saved[0].read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
