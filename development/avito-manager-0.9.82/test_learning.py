import unittest
from dialog_learning import Feedback, propose_rule, scrub_training_text

class LearningTests(unittest.TestCase):
    def f(self, chat: str, account: int = 101, reviewed: bool = True,
          training: bool = True, tag: str = 'ask_dimensions',
          reply: str = 'Уточните размеры кухни'):
        return Feedback(1, account, chat, 'listing12', f'in-{chat}',
                        tag, training, reviewed, reply)

    def test_no_self_activation_under_three_distinct_chats(self):
        self.assertIsNone(propose_rule([self.f('c1'), self.f('c1'), self.f('c2')],
                                       1, 101, 'ask_dimensions'))

    def test_all_accounts_isolated(self):
        feedback = [self.f('c1'), self.f('c2'), self.f('c3', account=202)]
        self.assertIsNone(propose_rule(feedback, 1, 101, 'ask_dimensions'))

    def test_requires_manager_selection_and_review(self):
        feedback = [self.f('c1'), self.f('c2', reviewed=False),
                    self.f('c3', training=False), self.f('c4')]
        self.assertIsNone(propose_rule(feedback, 1, 101, 'ask_dimensions'))

    def test_rules_not_automatically_enabled(self):
        candidate = propose_rule([self.f('c1'), self.f('c2'), self.f('c3')],
                                 1, 101, 'ask_dimensions')
        self.assertEqual(candidate.state, 'awaiting_admin_approval')
        self.assertEqual(candidate.distinct_chats, 3)

    def test_scrubs_phone_and_email(self):
        text = scrub_training_text('Напишите мне 8 (999) 123-45-67 и a@b.com')
        self.assertNotIn('999', text)
        self.assertNotIn('a@b.com', text)

    def test_reason_allowlist(self):
        with self.assertRaises(ValueError):
            self.f('c1', tag='send_now_without_approval')

    def test_outcome_not_inferred_from_approval(self):
        feedback = [self.f('c1'), self.f('c2'), self.f('c3')]
        self.assertTrue(all(not f.outcome_verified for f in feedback))
        self.assertIsNotNone(propose_rule(feedback, 1, 101, 'ask_dimensions'))

if __name__ == '__main__':
    unittest.main()
