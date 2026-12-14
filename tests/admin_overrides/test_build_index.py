import sys, pathlib, unittest
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
import build_search_index as bsi

class IndexTests(unittest.TestCase):
    def test_fixture_index_shape(self):
        lines = bsi.build(ROOT / 'tests/admin_overrides/fixtures')
        self.assertEqual(len(lines), 4)
        self.assertEqual({l['qid'] for l in lines}, {'Q1000000001','Q1000000002','Q1000000003'})
        for line in lines:
            self.assertIn('snippet', line)
            self.assertIn('path', line)
            self.assertLessEqual(len(line['snippet']), 200)

if __name__ == '__main__':
    unittest.main()
