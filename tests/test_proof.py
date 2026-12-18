import json
import tempfile
import unittest
from pathlib import Path

from arkitekton import proof


def fake_runner(answers, costs):
    def run(real_claude, model, prompt, cwd, extra_args=()):
        return {"session_id": "x", "cost": costs[model], "answer": answers[model], "seconds": 1.0, "error": None}
    return run


TASKS = [{"id": "A", "prompt": "p", "expect": r"^55$"}, {"id": "B", "prompt": "q", "expect": r"^yes$"}]


class ProofTest(unittest.TestCase):
    def test_a_pattern_decides_pass_or_fail_and_none_means_unchecked(self):
        self.assertTrue(proof.passes("55", r"^55$"))
        self.assertFalse(proof.passes("56", r"^55$"))
        self.assertIsNone(proof.passes("anything", None))

    def test_the_saving_is_the_difference_of_the_real_charges(self):
        base, cheap = proof.run_all(TASKS, "sonnet", "haiku", "claude", ".", runner_fn=fake_runner(
            {"sonnet": "55", "haiku": "55"}, {"sonnet": 0.20, "haiku": 0.01}))
        s = proof.summarize(TASKS, base, cheap)
        self.assertAlmostEqual(s["base_cost"], 0.40)
        self.assertAlmostEqual(s["saved"], 0.38)
        self.assertAlmostEqual(s["saved_pct"], 95.0)

    def test_a_cheap_failure_is_named_and_limits_the_claim(self):
        base, cheap = proof.run_all(TASKS, "sonnet", "haiku", "claude", ".", runner_fn=fake_runner(
            {"sonnet": "55", "haiku": "56"}, {"sonnet": 0.20, "haiku": 0.01}))
        s = proof.summarize(TASKS, base, cheap)
        self.assertEqual(s["failed_tasks"], ["A", "B"])
        text = proof.format_report(s, "sonnet", "haiku")
        self.assertIn("haiku FAILED A, B", text)
        self.assertIn("only for the tasks it passes", text)

    def test_all_pass_says_no_quality_was_lost(self):
        tasks = [{"id": "A", "prompt": "p", "expect": r"^55$"}]
        base, cheap = proof.run_all(tasks, "sonnet", "haiku", "claude", ".", runner_fn=fake_runner(
            {"sonnet": "55", "haiku": "55"}, {"sonnet": 0.20, "haiku": 0.01}))
        text = proof.format_report(proof.summarize(tasks, base, cheap), "sonnet", "haiku", projected=0.21)
        self.assertIn("passed every check", text)
        self.assertIn("projection", text)

    def test_tasks_without_an_expected_answer_say_quality_was_not_checked(self):
        tasks = [{"id": "U1", "prompt": "p"}]
        base, cheap = proof.run_all(tasks, "sonnet", "haiku", "claude", ".", runner_fn=fake_runner(
            {"sonnet": "a", "haiku": "b"}, {"sonnet": 0.2, "haiku": 0.01}))
        self.assertIn("quality was not checked", proof.format_report(proof.summarize(tasks, base, cheap), "sonnet", "haiku"))

    def test_a_tasks_file_replaces_the_built_in_tasks(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "t.json"
            path.write_text(json.dumps([{"prompt": "mine", "expect": "x"}, {"prompt": "yours"}]))
            tasks = proof.load_tasks(str(path))
        self.assertEqual([t["id"] for t in tasks], ["U1", "U2"])
        self.assertEqual(len(proof.load_tasks(None, 3)), 3)

    def test_the_built_in_expectations_accept_the_right_answers(self):
        right = {"T1": "55", "T2": '{"name": "Ada", "age": 36}', "T3": "bob@x.org\nann@y.com",
                 "T4": "apple\nbanana\nfig\npear", "T5": "IndexError", "T6": "10"}
        for task in proof.DEFAULT_TASKS:
            self.assertTrue(proof.passes(right[task["id"]], task["expect"]), task["id"])
            self.assertFalse(proof.passes("wrong", task["expect"]), task["id"])


if __name__ == "__main__":
    unittest.main()
