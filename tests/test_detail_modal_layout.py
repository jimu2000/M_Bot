"""Instance detail modal: footer wrap + non-blocking detail API.

详情弹窗：底部按钮全宽度换行；详情接口不同步 SSH 探查。
"""
import inspect
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


class DetailModalLayoutTest(unittest.TestCase):
    def test_modal_foot_wraps_at_every_width(self):
        css = (ROOT / "web/static/css/base.css").read_text(encoding="utf-8")
        foot = css.split(".modal-foot {", 1)[1].split("}", 1)[0]
        self.assertIn("flex-wrap: wrap", foot)
        self.assertIn(".modal-foot .btn", css)
        self.assertIn("#detail-modal .modal-box { max-width: 560px; }", css)

    def test_detail_api_no_sync_ssh_probe(self):
        from web.routes import instances as mod
        src = inspect.getsource(mod.detail)
        self.assertNotIn("get_cpu_model(", src)
        self.assertNotIn("get_os_version(", src)
        self.assertNotIn("probe_ipv6_disabled(", src)
        self.assertIn("_refresh_detail_background", src)

    def test_frontend_renders_known_and_resets_ssh_port(self):
        js = (ROOT / "web/static/js/instances.js").read_text(encoding="utf-8")
        self.assertIn('document.getElementById("detail-ssh-port").textContent = loadingText;', js)
        self.assertIn("loadDetailSshPort(instId, seq);\n    loadDetailRootPassword(instId, seq);", js)


if __name__ == "__main__":
    unittest.main()
