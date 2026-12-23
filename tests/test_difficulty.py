import unittest

from contribmatch.services.difficulty import assess_difficulty


class DifficultyTests(unittest.TestCase):
    def test_labels_are_normalized_and_fit_varies_with_experience(self):
        self.assertEqual(assess_difficulty(['Good-first-issue'], 'beginner')[:2], ('beginner', 1.0))
        self.assertEqual(assess_difficulty(['difficulty: hard'], 'beginner')[:2], ('advanced', .25))
        self.assertEqual(assess_difficulty(['difficulty: hard'], 'advanced')[:2], ('advanced', 1.0))

    def test_ambiguous_blocked_and_conflicting_issues_stay_neutral(self):
        for labels, evidence in [
            (['help wanted', 'easy to reproduce', 'documentation'], 'No explicit'),
            (['Good first issue', 'status: blocked'], 'prerequisites'),
            (['difficulty: hard', 'good first issue'], 'Conflicting'),
        ]:
            with self.subTest(labels=labels):
                level, score, reason = assess_difficulty(labels, 'beginner')
                self.assertEqual((level, score), ('unknown', .5))
                self.assertIn(evidence, reason)
