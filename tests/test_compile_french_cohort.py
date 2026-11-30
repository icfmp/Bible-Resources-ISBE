"""Test compact editorial input and whole-article cohort selection."""
import unittest
from scripts.compile_french_cohort import compact_target, plan_cohort, word_count


def record(ident="a", source=" Old prose "):
    return {"article_id": ident, "blocks": [
        [1, "# ", [[1, "text", "NAME"]]],
        [2, "", [[2, "text", source], "⟦ISBE:KEEP:3:Jn 1:1⟧", [3, "tail", " after."]]],
        [4, "", ["⟦ISBE:FIX:4:text⟧"]],
    ]}


class CompactCheckpointTests(unittest.TestCase):
    def test_expands_blocks_preserves_boundaries_and_explicit_keep(self):
        target = compact_target(record(), {"article_id": "a", "blocks": {
            "1": {"keep": "Proper name"}, "2": ["Texte français", " ensuite."]}})
        self.assertEqual(target["targets"], ["NAME", " Texte français ", " ensuite."])
        self.assertEqual(target["preserve"], {"1:text": "Proper name"})

    def test_editor_supplied_whitespace_is_not_removed(self):
        target = compact_target(record(), {"article_id": "a", "blocks": {
            "1": "NOM ", "2": ["Texte français\u00a0", " ensuite."]}})
        self.assertEqual(target["targets"], ["NOM ", " Texte français\u00a0", " ensuite."])

    def test_fails_closed(self):
        for blocks in (
            {"1": "NAME", "2": ["Texte", "ensuite."]},
            {"1": {"keep": ""}, "2": ["Texte", "ensuite."]},
            {"1": "NOM", "2": ["Texte"]},
            {"1": "NOM"},
            {"1": "NOM", "2": ["Texte", "ensuite."], "4": "New"},
        ):
            with self.subTest(blocks=blocks), self.assertRaises(ValueError):
                compact_target(record(), {"article_id": "a", "blocks": blocks})

    def test_whole_articles_and_oversized_single_entry(self):
        recs = [record("a"), record("b"), record("c", "one two three four five six")]
        self.assertEqual(word_count(recs[0]), 4)
        self.assertEqual(plan_cohort(recs, 0, 9), (2, 8, 8))
        self.assertEqual(plan_cohort(recs, 2, 5), (3, 8, None))
