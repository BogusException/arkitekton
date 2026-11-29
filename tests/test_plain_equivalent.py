import unittest

from architekton import journal


def row(cost_baseline, context, turns=2):
    return {"baseline_model": "opus", "cost_baseline_usd": cost_baseline, "tokens_context": context, "turns": turns}


class PlainEquivalentTest(unittest.TestCase):
    def test_one_session_is_its_own_baseline(self):
        self.assertAlmostEqual(journal.plain_equivalent([row(1.0, 100_000)]), 1.0)

    def test_extra_sessions_do_not_pay_for_context_again(self):
        rows = [row(1.0, 100_000), row(1.0, 100_000), row(1.0, 100_000)]
        plain = journal.plain_equivalent(rows)
        # two extra copies of 100k tokens at opus input 4.00/1M: write 1.25x plus one cache read at 0.1x
        extra = 2 * 100_000 * (4.0 / 1_000_000) * (1.25 + 0.10)
        self.assertAlmostEqual(plain, 3.0 - extra)

    def test_rows_without_a_context_size_are_left_alone(self):
        rows = [row(1.0, None), row(1.0, None)]
        self.assertAlmostEqual(journal.plain_equivalent(rows), 2.0)

    def test_never_below_zero(self):
        rows = [row(0.01, 10_000_000), row(0.01, 10_000_000)]
        self.assertEqual(journal.plain_equivalent(rows), 0.0)

    def test_context_comes_from_the_first_call_in_the_transcript(self):
        import json
        import tempfile
        lines = [
            {"message": {"usage": {"input_tokens": 5, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 900, "output_tokens": 1}}},
            {"message": {"usage": {"input_tokens": 6, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 50, "output_tokens": 1}}},
        ]
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as handle:
            handle.write("\n".join(json.dumps(x) for x in lines))
        self.assertEqual(journal._read_token_usage(handle.name)["tokens_context"], 1005)


if __name__ == "__main__":
    unittest.main()
