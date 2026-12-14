import os, re, unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def read(p):
    with open(os.path.join(ROOT,p),encoding='utf-8') as f: return f.read()
class LowSeverityFixes(unittest.TestCase):
    def test_no_version_in_asset_urls(self):
        tdir=os.path.join(ROOT,'web/templates')
        for f in os.listdir(tdir):
            if f.endswith('.html'):
                self.assertNotIn('?v={{ app_version }}', read(os.path.join('web/templates',f)), f)
        self.assertIn('ASSET_VERSION', read('web/routes/pages.py'))
    def test_no_jsdelivr(self):
        self.assertNotIn('cdn.jsdelivr.net', read('web/templates/terminal.html'))
        self.assertNotIn('cdn.jsdelivr.net', read('web/app.py').split('"""')[2] if read('web/app.py').count('"""')>2 else '')
        for p in ['web/static/js/vendor/xterm.js','web/static/js/vendor/xterm-addon-fit.js','web/static/css/vendor/xterm.css']:
            self.assertTrue(os.path.getsize(os.path.join(ROOT,p))>0,p)
    def test_csp_style_tightened(self):
        s=read('web/app.py')
        self.assertIn("style-src 'self';",s)
        self.assertIn("style-src-attr 'unsafe-inline'",s)
        tdir=os.path.join(ROOT,'web/templates')
        for f in os.listdir(tdir):
            if f.endswith('.html'):
                self.assertNotIn('<style>', read(os.path.join('web/templates',f)), f)
    def test_nginx_duplicate_header_cleanup(self):
        s=read('install.sh')
        self.assertIn('strip_duplicate_security_headers',s)
        # template itself must not add the app-owned headers
        m=re.search(r"NGINX_SECURITY_HEADERS='([^']*)'",s)
        self.assertIsNotNone(m)
        self.assertNotIn('X-Frame-Options',m.group(1))
if __name__=='__main__': unittest.main()
