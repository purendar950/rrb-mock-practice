import sys, pathlib, json, tempfile, shutil, unittest
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
import apply_overrides as ao

class ApplyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        (self.tmp / 'chunks/examwise/rrb/alp').mkdir(parents=True)
        (self.tmp / 'chunks/chapterwise/rrb/gk').mkdir(parents=True)
        shutil.copy(ROOT / 'tests/admin_overrides/fixtures/chunks/examwise/rrb/alp/sample.js', self.tmp / 'chunks/examwise/rrb/alp/sample.js')
        shutil.copy(ROOT / 'tests/admin_overrides/fixtures/chunks/chapterwise/rrb/gk/sample.js', self.tmp / 'chunks/chapterwise/rrb/gk/sample.js')
        kind, _, fixture_value, _ = ao.parse_chunk((self.tmp / 'chunks/examwise/rrb/alp/sample.js').read_text())
        self.items = {
            'Q1000000001': {'set': {'a': 1, 's': '<p>Fixed <b>key</b></p>'}, 'reason': 'wrong key', 'base_hash': ao.question_hash(fixture_value[0]['qs'][0])},
            'Q1000000002': {'hide': True, 'reason': 'image options missing'},
            'Q9999999999': {'set': {'q': 'ghost'}, 'reason': 'unknown id'},
        }

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_applies_hides_warns_and_is_idempotent(self):
        summary = ao.apply(self.tmp, {'version': 1, 'items': self.items}, strict=False)
        self.assertEqual(summary['applied'], 1, summary)
        self.assertEqual(summary['hidden'], 1, summary)
        self.assertIn('Q9999999999', summary['warnings'][0], summary)
        first = (self.tmp / 'chunks/examwise/rrb/alp/sample.js').read_text()
        self.assertIn('Fixed <b>key</b>', first)
        self.assertNotIn('Q1000000002', first)
        summary2 = ao.apply(self.tmp, {'version': 1, 'items': self.items}, strict=False)
        self.assertEqual(summary2['applied'], 0, summary2)
        self.assertEqual(summary2['conflicts'], 0, summary2)
        self.assertEqual(summary2['hidden'], 0, summary2)
        self.assertFalse(any('conflict' in w for w in summary2['warnings']), summary2)
        self.assertEqual((self.tmp / 'chunks/examwise/rrb/alp/sample.js').read_text(), first)

    def test_strict_mode_fails_on_changed_base(self):
        items = {'Q1000000001': {'set': {'a': 0}, 'base_hash': 'stale', 'reason': 'x'}}
        with self.assertRaisesRegex(Exception, 'conflict'):
            ao.apply(self.tmp, {'version': 1, 'items': items}, strict=True)

    def test_hidden_qid_removed_from_chapterwise_index(self):
        import shutil
        target = self.tmp / 'chunks/chapterwise/rrb/comp/index.js'
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / 'tests/admin_overrides/fixtures/chunks/chapterwise/rrb/comp/index.js', target)
        ao.apply(self.tmp, {'version': 1, 'items': {'Q1000000002': {'hide': True}}}, strict=False)
        text = target.read_text()
        self.assertNotIn('Q1000000002', text)
        self.assertIn('Q1000000001', text)
        self.assertNotIn('"qCount":2', text)

    def test_chapterwise_hide_removes_key(self):
        ao.apply(self.tmp, {'version': 1, 'items': {'Q1000000002': {'hide': True}}}, strict=False)
        text = (self.tmp / 'chunks/chapterwise/rrb/gk/sample.js').read_text()
        self.assertNotIn('Q1000000002', text)
        self.assertIn('Q1000000003', text)

if __name__ == '__main__':
    unittest.main()
