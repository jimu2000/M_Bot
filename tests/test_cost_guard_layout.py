import pathlib, unittest
ROOT = pathlib.Path(__file__).resolve().parent.parent
class CostGuardLayout(unittest.TestCase):
    def test_grouped_cards(self):
        html = (ROOT/"web/templates/monthly_cost.html").read_text()
        for key in ("group_switch","group_action","group_depth","group_thresholds","group_protected"):
            self.assertIn(f"cost_guard.{key}", html)
        self.assertNotIn("cost-guard-grid", html)
        self.assertIn("@media (max-width: 720px)", html)
        self.assertIn("overflow-wrap: anywhere", html)
        for cid in ("cg-enabled","cg-interval","cg-action","cg-stop-order","cg-scope",
                    "cg-protected-last-downscale","cg-release-ips","cg-delete-volumes",
                    "cg-thresholds","cg-protected","cg-save","cg-check"):
            self.assertEqual(html.count(f'id="{cid}"'), 1, cid)
    def test_i18n_and_threshold_markup(self):
        i18n = (ROOT/"web/static/js/i18n.js").read_text()
        for key in ("group_switch","group_action","group_depth","group_thresholds","group_protected"):
            self.assertIn(f'"cost_guard.{key}"', i18n)
        js = (ROOT/"web/static/js/monthly_cost.js").read_text()
        self.assertIn('class=\\"cg-threshold\\"', js)
        self.assertNotIn('style=\\"width:90px;\\"', js)
if __name__ == "__main__":
    unittest.main()

class EnvProtectedDisplay(unittest.TestCase):
    def test_public_shape_lists_env_protected(self):
        import os
        from unittest import mock
        from tgbot.cost_guard import public_cost_guard
        with mock.patch.dict(os.environ,
                             {"MBOT_PROTECTED_DD_IPS": "203.0.113.10, 203.0.113.11"}):
            data = public_cost_guard(profiles=[])
        self.assertEqual(data["env_protected_count"], 2)
        self.assertEqual([x["ip"] for x in data["env_protected"]],
                         ["203.0.113.10", "203.0.113.11"])
        self.assertTrue(all("name" in x for x in data["env_protected"]))
    def test_frontend_chips_readonly(self):
        html = (ROOT/"web/templates/monthly_cost.html").read_text()
        self.assertIn('id="cg-env-protected" class="cg-env-protected"', html)
        js = (ROOT/"web/static/js/monthly_cost.js").read_text()
        self.assertIn("data.env_protected", js)
        self.assertIn("cg-chip", js)
