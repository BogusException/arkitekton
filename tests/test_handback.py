import unittest

from arkitekton import advisor, runner


def task(tid, prompt, deps=()):
    return runner.Task(id=tid, title=f"t{tid}", prompt=prompt, depends_on=list(deps))


class SplitProtectedTest(unittest.TestCase):
    def test_hook_and_settings_paths_go_back(self):
        tasks = [
            task("1", "Edit .claude/hooks/notify.sh to escape quotes"),
            task("2", "Change /home/u/proj/.claude/settings.json"),
            task("3", "Change .claude/settings.local.json"),
            task("4", "Fix src/app.py"),
        ]
        run, back = advisor.split_protected(tasks)
        self.assertEqual([t.id for t in run], ["4"])
        self.assertEqual([t.id for t in back], ["1", "2", "3"])

    def test_dependents_follow_through_a_chain(self):
        tasks = [
            task("1", "Edit .claude/hooks/a.sh"),
            task("2", "Review the result", deps=["1"]),
            task("3", "Summarise", deps=["2"]),
            task("4", "Unrelated work"),
        ]
        run, back = advisor.split_protected(tasks)
        self.assertEqual([t.id for t in run], ["4"])
        self.assertEqual([t.id for t in back], ["1", "2", "3"])

    def test_other_claude_paths_stay(self):
        tasks = [task("1", "Read .claude/rules/code-quality.md and report"),
                 task("2", "Write ~/.claude/arkitekton/notes.txt")]
        run, back = advisor.split_protected(tasks)
        self.assertEqual(len(run), 2)
        self.assertEqual(back, [])


if __name__ == "__main__":
    unittest.main()
