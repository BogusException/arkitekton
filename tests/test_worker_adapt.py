import unittest

from architekton import advisor, config, runner

EASY = "Fix the typo in the README."
HARD = ("Design a distributed lock manager with fencing tokens. Prove its safety under network "
        "partitions and clock skew, refactor the architecture across all modules, and write a threat "
        "model and a migration plan.")


def task(id, prompt, model):
    return runner.Task(id=id, title=id, prompt=prompt, model=model, depends_on=[], thinking="", timeout=60.0)


class WorkerAdaptTest(unittest.TestCase):
    def test_a_hard_task_on_haiku_moves_up(self):
        tasks = [task("1", HARD, "haiku")]
        notes, scores = advisor.assess_workers(tasks, config.load())
        self.assertNotEqual(tasks[0].model, "haiku")
        self.assertEqual(len(notes), 1)
        self.assertIn("1", scores)
        self.assertIn("UP", notes[0])

    def test_an_easy_task_stays_on_haiku(self):
        tasks = [task("1", EASY, "haiku")]
        self.assertEqual(advisor.assess_workers(tasks, config.load())[0], [])
        self.assertEqual(tasks[0].model, "haiku")

    def test_a_middling_task_stays_on_haiku(self):
        thresholds = config.load()["thresholds"]
        self.assertEqual(advisor.worker_tier(0.50, thresholds, 0.60), "haiku")
        self.assertEqual(advisor.worker_tier(0.62, thresholds, 0.60), "sonnet")
        self.assertEqual(advisor.worker_tier(0.70, thresholds, 0.60), "opus")

    def test_a_model_is_never_lowered(self):
        tasks = [task("1", EASY, "opus")]
        advisor.assess_workers(tasks, config.load())
        self.assertEqual(tasks[0].model, "opus")


class LeanArgsTest(unittest.TestCase):
    def test_lean_args_keep_only_the_cost_journal_hook(self):
        import json
        args = runner.lean_args()
        self.assertEqual(args[:2], ["--setting-sources", "project"])
        settings = json.loads(args[args.index("--settings") + 1])
        commands = [h["command"] for g in settings["hooks"]["Stop"] for h in g["hooks"]]
        self.assertEqual(len(commands), 1)
        self.assertTrue(commands[0].endswith("cost-journal.sh"))


if __name__ == "__main__":
    unittest.main()
