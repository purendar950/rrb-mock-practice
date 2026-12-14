import sys, pathlib, unittest
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / 'scripts'))
import sanitize_html as sh

class SanitizeTests(unittest.TestCase):
    def test_strips_scripts_and_handlers(self):
        dirty = '<p onclick="alert(1)">Hi<script>alert(2)</script><img src="javascript:alert(3)" onerror="x()"></p><a href="javascript:evil()">x</a>'
        clean = sh.sanitize_html(dirty)
        self.assertNotRegex(clean, r'script|onerror|onclick|javascript:', clean)
        self.assertTrue(clean.startswith('<p>Hi'), clean)

    def test_keeps_allowed_tags_and_known_host(self):
        html = '<p><b>Q</b><br><img src="https://cdn.testbook.com/x.png" style="max-width:100%;height:auto;text-align:center"></p><ul><li>A</li></ul>'
        clean = sh.sanitize_html(html)
        self.assertIn('<p><b>Q</b><br>', clean)
        self.assertIn('cdn.testbook.com', clean)
        self.assertIn('max-width:100%', clean)
        self.assertNotIn('<div', clean)

    def test_rejects_offhost_images_and_unsafe_style(self):
        clean = sh.sanitize_html('<img src="https://evil.example/x.png"><span style="background:url(javascript:x);color:red">T</span>')
        self.assertNotIn('evil.example', clean)
        self.assertNotIn('background', clean)
        self.assertIn('<span>T</span>', clean)

    def test_patch_allowlist(self):
        patch = sh.sanitize_patch({'a': 1, 'q': '<b>ok</b>', 'is_admin': True, 'role': 'owner', 'o': ['<i>A</i>', '<script>x</script>']})
        self.assertEqual(patch['a'], 1)
        self.assertIn('<b>ok</b>', patch['q'])
        self.assertNotIn('is_admin', patch)
        self.assertNotIn('role', patch)
        self.assertNotIn('script', patch['o'][1])

if __name__ == '__main__':
    unittest.main()
