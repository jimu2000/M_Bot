#!/usr/bin/env python3
"""M_Bot v2.43.6: rescue-page SSH-lockout tutorial regression tests.

Covers: the zh/en static fragments exist and carry the full tutorial
(11 sections + appendix), contain no real values (placeholders only),
and are wired into the rescue page (card + i18n keys + rescue.js loader
that follows the panel language switch); the Telegram /rescue menu has
the matching rs:sshlock entry.

Run: python3 -m unittest tests.test_ssh_lockout_tutorial -v

Note: all literals below are placeholders, no real OCIDs / IPs / domains.
The leak patterns are imported from test_shrink_tutorial so the same
regex literals are not duplicated into another file.
"""

import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


from tests.test_shrink_tutorial import LEAK_RES  # noqa: E402

ZH_HEADINGS = ["结论先行", "前置条件", "停机并拆启动盘",
               "启动盘挂到辅助机", "挂载并核对密钥",
               "关密码登录", "拆盘、装回、开机", "验证",
               "注意", "兜底：密码重置", "附录：命令速查"]
# Body is Chinese by design in both fragments; only the title is bilingual.
EN_TITLE = "SSH Recovery After Lockout (Add Your Key, Password Off by Default)"
ZH_TITLE = "锁定后恢复 SSH（加用户密钥、密码默认关）"

SSHLOCK_I18N_KEYS = ["rescue.sshlock_title", "rescue.sshlock_note",
                     "rescue.sshlock_show", "rescue.sshlock_hide",
                     "rescue.sshlock_load_failed"]


class TestSshLockoutTutorialFragments(unittest.TestCase):
    """Static fragments: full content, redacted, panel-styled."""

    def test_fragments_exist_and_cover_all_sections(self):
        for lang in ("zh", "en"):
            html = read(f"web/static/docs/ssh-lockout-tutorial-{lang}.html")
            for h in ZH_HEADINGS:
                self.assertIn(h, html, f"{lang} fragment missing section: {h}")
            self.assertEqual(html.count("<h2>"), 11,
                             f"{lang} fragment should have 11 h2 sections")
        self.assertIn(ZH_TITLE,
                      read("web/static/docs/ssh-lockout-tutorial-zh.html"))
        self.assertIn(EN_TITLE,
                      read("web/static/docs/ssh-lockout-tutorial-en.html"))

    def test_fragments_have_no_real_values(self):
        for lang in ("zh", "en"):
            html = read(f"web/static/docs/ssh-lockout-tutorial-{lang}.html")
            for rx in LEAK_RES:
                m = rx.search(html)
                if m is not None:
                    self.fail(f"{lang} fragment leaks a real value: "
                              f"{rx.pattern!r} -> {m.group(0)!r}")

    def test_fragments_carry_the_measured_steps(self):
        # 实测关键点必须写进教程：挂载记录 ID 即实例 OCID、detach 的
        # --wait-for-state 只接受 work-request 状态、chroot 内 sshd -t
        # 的 Exec format error 属预期、密码重置只是兜底。
        for lang in ("zh", "en"):
            html = read(f"web/static/docs/ssh-lockout-tutorial-{lang}.html")
            for needle in ("挂载记录的 ID 就是实例 OCID",
                           "只接受 work-request 状态",
                           "Exec format error",
                           "PasswordAuthentication",
                           "authorized_keys",
                           "串行控制台登录用",
                           "只存面板凭据"):
                self.assertIn(needle, html,
                              f"{lang} fragment missing measured step: {needle}")

    def test_fragments_tables_are_panel_styled(self):
        for lang in ("zh", "en"):
            html = read(f"web/static/docs/ssh-lockout-tutorial-{lang}.html")
            self.assertEqual(html.count('<div class="table-wrap">'
                                        '<table class="data">'), 2,
                             f"{lang} fragment should wrap 2 tables")
            body = html.split("-->", 1)[1]  # skip the header comment
            self.assertNotIn("<html>", body)
            self.assertNotIn("<body>", body)
            self.assertIn('<div class="shrink-tutorial">', body)


class TestSshLockoutTutorialWiring(unittest.TestCase):
    """Rescue page wiring: card, i18n keys, loader, styles."""

    def test_rescue_page_has_tutorial_card(self):
        html = read("web/templates/rescue.html")
        self.assertIn('id="btn-sshlock-tutorial"', html)
        self.assertIn('id="sshlock-tutorial"', html)
        self.assertIn('data-i18n="rescue.sshlock_title"', html)
        self.assertIn('data-i18n="rescue.sshlock_note"', html)

    def test_i18n_keys_have_zh_and_en(self):
        js = read("web/static/js/i18n.js")
        for key in SSHLOCK_I18N_KEYS:
            m = re.search(re.escape(f'"{key}"') + r": \{ zh: \"(.+?)\", en: \"(.+?)\" \}",
                          js)
            self.assertIsNotNone(m, f"i18n.js missing {key}")
            self.assertTrue(m.group(1).strip(), f"{key} zh empty")
            self.assertTrue(m.group(2).strip(), f"{key} en empty")

    def test_rescue_js_loads_fragment_by_language(self):
        js = read("web/static/js/rescue.js")
        self.assertIn('/static/docs/ssh-lockout-tutorial-" + lang + ".html', js)
        self.assertIn("setSshlockOpen", js)
        self.assertNotIn("confirm(", js.replace("window.confirm", ""),
                         "tutorial loader must not use confirm()")


class TestSshLockoutTutorialBot(unittest.TestCase):
    """Telegram /rescue menu carries the matching tutorial entry."""

    def test_bot_menu_has_sshlock_button(self):
        from tgbot.rescue import (SSH_LOCKOUT_TUTORIAL_TEXT,
                                  rescue_menu_keyboard)
        keyboard = rescue_menu_keyboard()
        callbacks = [b.callback_data for row in keyboard.inline_keyboard
                     for b in row]
        self.assertIn("rs:sshlock", callbacks)
        self.assertIn("锁定后恢复 SSH", SSH_LOCKOUT_TUTORIAL_TEXT)
        self.assertIn("PasswordAuthentication", SSH_LOCKOUT_TUTORIAL_TEXT)
        self.assertIn("authorized_keys", SSH_LOCKOUT_TUTORIAL_TEXT)
        self.assertIn("密码重置是已实施的串行控制台兜底", SSH_LOCKOUT_TUTORIAL_TEXT)
        for rx in LEAK_RES:
            m = rx.search(SSH_LOCKOUT_TUTORIAL_TEXT)
            if m is not None:
                self.fail(f"bot tutorial text leaks a real value: "
                          f"{rx.pattern!r} -> {m.group(0)!r}")


if __name__ == "__main__":
    unittest.main()
