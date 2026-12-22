#!/usr/bin/env python3
"""顶层「域名」入口（Web /domains + TG 菜单 55）单元测试。

绑定关系没有本地登记表：Cloudflare A 记录 content == 实例公网
IP 即绑定。覆盖：bindings 匹配逻辑（mock CF + 实例）、未绑定、
CF 未配置 warning（不假装未绑定）、部分 Zone 失败、解绑二次
确认与接口、导航入口、实例详情按钮跳转、TG 菜单项与一览/
解绑流程。全部 mock，不碰真实 Cloudflare / OCI；测试数据只用
example.com / 203.0.113.x / 假 hex id。

运行：python3 -m unittest tests.test_domains_page -v
"""

import os
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from tgbot import bind_domain as bd
from tgbot import config as bot_config
from tgbot import i18n as bot_i18n
from tgbot.bind_domain import CloudflareError
from tgbot.keyboards import ORACLE_MENU_ITEMS
from tests.test_web_dns import TEST_PASSWORD
from web.app import create_app
from web.auth import LOGIN_GUARD, SESSIONS, hash_password
from web.routes import bind_domain as web_bd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEST_USER_ID = 123456
TEST_CHAT_ID = 654321

ZONE_ID = "a" * 32
ZONE_ID_2 = "b" * 32
REC_ID = "c" * 32
REC_ID_2 = "d" * 32
REC_ID_3 = "e" * 32
INSTANCE_ID = "ocid1.instance.oc1.test000000000000000000000001"
INSTANCE_ID_2 = "ocid1.instance.oc1.test000000000000000000000002"
FAKE_IP = "203.0.113.10"
FAKE_IP_2 = "203.0.113.20"
OTHER_IP = "203.0.113.99"


def _cf_error(kind):
    err = CloudflareError("mock cloudflare failure")
    err.kind = kind
    return err


class FakeCF:
    """内存版 Cloudflare 客户端（Zone / 记录 / 删除）。"""

    def __init__(self, zones=None, records=None, fail_zones=()):
        self.zones = list(zones if zones is not None else [
            {"id": ZONE_ID, "name": "example.com", "status": "active"},
            {"id": ZONE_ID_2, "name": "example.org", "status": "active"},
        ])
        self.records = list(records or [])
        self.fail_zones = set(fail_zones)
        self.deleted = []

    def list_zones(self):
        return self.zones

    def get_zone(self, zone_id):
        for zone in self.zones:
            if zone.get("id") == zone_id:
                return zone
        return None

    def list_dns_records(self, zone_id, type=None, name=None):
        if zone_id in self.fail_zones:
            raise _cf_error("api")
        return [r for r in self.records
                if r.get("zone_id") == zone_id
                and (type is None or r.get("type") == type)
                and (name is None or r.get("name") == name)]

    def delete_dns_record(self, zone_id, record_id):
        self.deleted.append((zone_id, record_id))
        self.records = [r for r in self.records
                        if r.get("id") != record_id]
        return True


def _record(rec_id, name, content, zone_id=ZONE_ID, proxied=False,
            rtype="A"):
    return {"id": rec_id, "type": rtype, "name": name,
            "content": content, "proxied": proxied, "ttl": 1,
            "zone_id": zone_id}


def _instances_payload():
    return {"ok": True, "profile": "DEFAULT", "region": "test-region-1",
            "instances": [
                {"id": INSTANCE_ID, "name": "AMD_2026-01-01",
                 "publicIp": FAKE_IP, "state": "RUNNING"},
                {"id": INSTANCE_ID_2, "name": "ARM_2026-01-02",
                 "publicIp": FAKE_IP_2, "state": "STOPPED"},
            ]}


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


# ================= 核心匹配逻辑 =================

class TestCollectBindings(unittest.TestCase):
    """collect_domain_bindings：A 记录 content 匹配实例 IP。"""

    def _normalized(self):
        return [bd.normalize_instance(inst)
                for inst in _instances_payload()["instances"]]

    def test_match_unbound_and_ignored(self):
        cf = FakeCF(records=[
            _record(REC_ID, "www.example.com", FAKE_IP, proxied=True),
            _record(REC_ID_2, "api.example.org", FAKE_IP,
                    zone_id=ZONE_ID_2),
            _record(REC_ID_3, "other.example.com", OTHER_IP),
            _record("f" * 32, "txt.example.com", FAKE_IP, rtype="TXT"),
        ])
        result = bd.collect_domain_bindings(cf, self._normalized())
        self.assertEqual(result["warnings"], [])
        self.assertEqual(result["zones_scanned"], 2)
        first, second = result["bindings"]
        self.assertEqual([d["fqdn"] for d in first["domains"]],
                         ["api.example.org", "www.example.com"])
        www = [d for d in first["domains"]
               if d["fqdn"] == "www.example.com"][0]
        self.assertEqual(www["zone_id"], ZONE_ID)
        self.assertEqual(www["zone_name"], "example.com")
        self.assertEqual(www["record_id"], REC_ID)
        self.assertEqual(www["content"], FAKE_IP)
        self.assertTrue(www["proxied"])
        # 第二台没有指向它的 A 记录：未绑定（空列表）。
        self.assertEqual(second["domains"], [])
        self.assertEqual(second["instance"]["state"], "STOPPED")

    def test_zone_failure_partial_warning(self):
        cf = FakeCF(
            records=[_record(REC_ID, "www.example.com", FAKE_IP)],
            fail_zones={ZONE_ID_2})
        result = bd.collect_domain_bindings(cf, self._normalized())
        self.assertEqual(len(result["warnings"]), 1)
        self.assertIn("example.org", result["warnings"][0])
        self.assertEqual(result["zones_scanned"], 1)
        self.assertEqual(
            [d["fqdn"] for d in result["bindings"][0]["domains"]],
            ["www.example.com"])

    def test_zone_cap_warning(self):
        cf = FakeCF(records=[
            _record(REC_ID_2, "api.example.org", FAKE_IP,
                    zone_id=ZONE_ID_2)])
        result = bd.collect_domain_bindings(
            cf, self._normalized(), max_zones=1)
        self.assertEqual(result["zones_total"], 2)
        self.assertEqual(result["zones_scanned"], 1)
        self.assertTrue(any("上限" in w for w in result["warnings"]))
        self.assertEqual(result["bindings"][0]["domains"], [])

    def test_normalize_both_shapes(self):
        web = bd.normalize_instance(
            {"id": "i1", "name": "n1", "publicIp": FAKE_IP,
             "state": "RUNNING"})
        raw = bd.normalize_instance(
            {"id": "i1", "display-name": "n1", "public-ip": FAKE_IP,
             "lifecycle-state": "RUNNING"})
        self.assertEqual(web, raw)


# ================= Web API / 页面 =================

class WebDomainsTestCase(unittest.TestCase):
    """Web 测试基类：建 app、登录、mock 实例列表与 CF。"""

    @classmethod
    def setUpClass(cls):
        cls._hash_patcher = patch("web.config.ADMIN_PASSWORD_HASH",
                                  hash_password(TEST_PASSWORD))
        cls._hash_patcher.start()
        cls.app = create_app()

    @classmethod
    def tearDownClass(cls):
        cls._hash_patcher.stop()

    def setUp(self):
        LOGIN_GUARD.reset()
        SESSIONS.reset()
        self.client = TestClient(self.app)
        self.client.headers.update({"Origin": "http://testserver"})
        self.client.post("/api/auth/login",
                         json={"username": "admin",
                               "password": TEST_PASSWORD})
        _csrf = self.client.get("/api/auth/csrf-token").json()
        if _csrf.get("csrfToken"):
            self.client.headers["x-csrf-token"] = _csrf["csrfToken"]
        self.cf = FakeCF(records=[
            _record(REC_ID, "www.example.com", FAKE_IP)])
        self._cf_patch = patch.object(
            web_bd, "get_configured_cf_client", return_value=self.cf)
        self._cf_patch.start()
        self.addCleanup(self._cf_patch.stop)
        self._list_patch = patch.object(
            web_bd, "list_instances_payload",
            return_value=_instances_payload())
        self._list_patch.start()
        self.addCleanup(self._list_patch.stop)
        self._profile_patch = patch.object(
            web_bd, "resolve_profile", return_value=(object(), "comp"))
        self._profile_patch.start()
        self.addCleanup(self._profile_patch.stop)


class TestBindingsApi(WebDomainsTestCase):
    """GET /api/domains/bindings。"""

    def test_bindings_ok(self):
        r = self.client.get("/api/domains/bindings")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["cf_status"], "ok")
        self.assertIsNone(body["warning"])
        first, second = body["bindings"]
        self.assertEqual(first["instance"]["name"], "AMD_2026-01-01")
        self.assertEqual(first["instance"]["public_ip"], FAKE_IP)
        self.assertEqual(first["instance"]["state"], "RUNNING")
        self.assertEqual([d["fqdn"] for d in first["domains"]],
                         ["www.example.com"])
        self.assertEqual(second["domains"], [])  # 未绑定

    def test_cf_not_configured_warning_not_unbound(self):
        self._cf_patch.stop()
        with patch.object(web_bd, "get_configured_cf_client",
                          side_effect=_cf_error("config")):
            r = self.client.get("/api/domains/bindings")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["cf_status"], "not_configured")
        self.assertIn("不是未绑定", body["warning"])
        # 实例照样列出，域名为空但靠 cf_status 区分未知/未绑定。
        self.assertEqual(len(body["bindings"]), 2)
        self.assertEqual(body["bindings"][0]["domains"], [])

    def test_cf_auth_error_warning(self):
        self._cf_patch.stop()
        with patch.object(web_bd, "get_configured_cf_client",
                          side_effect=_cf_error("auth")):
            body = self.client.get("/api/domains/bindings").json()
        self.assertEqual(body["cf_status"], "error")
        self.assertIn("不是未绑定", body["warning"])

    def test_partial_zone_failure(self):
        self.cf.fail_zones = {ZONE_ID_2}
        body = self.client.get("/api/domains/bindings").json()
        self.assertEqual(body["cf_status"], "partial")
        self.assertTrue(body["warnings"])
        self.assertEqual(
            [d["fqdn"] for d in body["bindings"][0]["domains"]],
            ["www.example.com"])

    def test_unauthorized_401(self):
        anon = TestClient(self.app)
        r = anon.get("/api/domains/bindings")
        self.assertEqual(r.status_code, 401)


class TestUnbindApi(WebDomainsTestCase):
    """DELETE /api/domains/bindings/{zone}/{record} 二次确认。"""

    def test_unbind_requires_confirm(self):
        r = self.client.delete(
            f"/api/domains/bindings/{ZONE_ID}/{REC_ID}")
        self.assertEqual(r.status_code, 400)
        self.assertTrue(r.json()["needs_confirm"])
        self.assertEqual(self.cf.deleted, [])

    def test_unbind_confirmed_deletes_a_record(self):
        r = self.client.delete(
            f"/api/domains/bindings/{ZONE_ID}/{REC_ID}?confirm=true"
            f"&expected_fqdn=www.example.com&expected_content={FAKE_IP}")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["deleted"])
        self.assertEqual(body["fqdn"], "www.example.com")
        self.assertEqual(self.cf.deleted, [(ZONE_ID, REC_ID)])

    def test_unbind_missing_record_404(self):
        r = self.client.delete(
            f"/api/domains/bindings/{ZONE_ID}/{REC_ID_2}?confirm=true"
            f"&expected_fqdn=www.example.com&expected_content={FAKE_IP}")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.cf.deleted, [])

    def test_unbind_invalid_id_400(self):
        r = self.client.delete(
            "/api/domains/bindings/not-a-zone/nope?confirm=true")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.cf.deleted, [])


class TestDomainsPageAndNav(WebDomainsTestCase):
    """页面 / 导航 / 实例详情跳转 / i18n。"""

    def test_domains_page_renders(self):
        r = self.client.get("/domains")
        self.assertEqual(r.status_code, 200)
        self.assertIn("domains-table", r.text)
        self.assertIn("domains.js", r.text)
        self.assertIn('data-i18n="nav.domains"', r.text)
        self.assertIn('href="/domains"', r.text)

    def test_domains_page_requires_login(self):
        anon = TestClient(self.app)
        r = anon.get("/domains", follow_redirects=False)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.headers["location"], "/login")

    def test_detail_button_jumps_to_domains_no_modal(self):
        template = _read("web/templates/instances.html")
        self.assertIn('id="detail-bind-domain-btn"', template)
        self.assertIn('href="/domains"', template)
        self.assertNotIn("bind-domain-modal", template)
        self.assertNotIn("bind-domain.js", template)
        self.assertFalse(os.path.exists(
            os.path.join(ROOT, "web/static/js/bind-domain.js")))
        instances_js = _read("web/static/js/instances.js")
        self.assertIn('"/domains?instance="', instances_js)

    def test_i18n_keys_bilingual(self):
        i18n_js = _read("web/static/js/i18n.js")
        self.assertIn('"nav.domains": { zh: "域名", en: "Domains" }',
                      i18n_js)
        for key in ("domains.title", "domains.unbound",
                    "domains.unknown", "domains.unbind_confirm",
                    "domains.editing"):
            self.assertIn(f'"{key}"', i18n_js)


# ================= TG 菜单 55 =================

def make_update(callback_data=None):
    update = MagicMock()
    update.effective_user.id = TEST_USER_ID
    update.effective_chat.id = TEST_CHAT_ID
    update.effective_message = MagicMock()
    update.effective_message.reply_text = AsyncMock()
    update.effective_message.text = None
    if callback_data is not None:
        query = MagicMock()
        query.data = callback_data
        query.answer = AsyncMock()
        update.callback_query = query
    else:
        update.callback_query = None
    return update


def make_context():
    context = MagicMock()
    context.user_data = {}
    context.bot_data = {}
    context.bot = MagicMock()
    context.bot.delete_message = AsyncMock()
    context.bot.send_message = AsyncMock()
    return context


def reply_text_of(update):
    mock = update.effective_message.reply_text
    if not mock.await_args_list:
        return None
    args, _kwargs = mock.await_args_list[-1]
    return args[0] if args else None


def callback_datas_of(update):
    mock = update.effective_message.reply_text
    _args, kwargs = mock.await_args_list[-1]
    markup = kwargs.get("reply_markup")
    return [button.callback_data
            for row in (markup.inline_keyboard if markup else [])
            for button in row]


def _tg_instances():
    return [
        {"id": INSTANCE_ID, "display-name": "AMD_2026-01-01",
         "lifecycle-state": "RUNNING", "public-ip": FAKE_IP},
        {"id": INSTANCE_ID_2, "display-name": "ARM_2026-01-02",
         "lifecycle-state": "RUNNING", "public-ip": FAKE_IP_2},
    ]


class TgDomainsTestCase(unittest.IsolatedAsyncioTestCase):
    """TG 测试基类：白名单 + 假 CF + 假实例列表。"""

    def setUp(self):
        self._allowed = patch.object(bot_config, "ALLOWED_USER_IDS",
                                     {TEST_USER_ID})
        self._allowed.start()
        self.addCleanup(self._allowed.stop)
        self.cf = FakeCF(records=[
            _record(REC_ID, "www.example.com", FAKE_IP)])
        self._cf_patch = patch.object(bd, "_get_cf_client",
                                      return_value=self.cf)
        self._cf_patch.start()
        self.addCleanup(self._cf_patch.stop)
        self._fetch_patch = patch.object(
            bd, "_fetch_domain_instances", return_value=_tg_instances())
        self._fetch_patch.start()
        self.addCleanup(self._fetch_patch.stop)


class TestTgMenuItem(unittest.TestCase):
    """菜单 55 在键盘 / i18n / 分发 / bot 注册里。"""

    def test_menu_item_55(self):
        items = dict(ORACLE_MENU_ITEMS)
        self.assertEqual(items["domains"], "55. 域名")
        self.assertEqual(len(ORACLE_MENU_ITEMS), 54)
        self.assertEqual(bot_i18n.menu_item_label("domains", "zh"),
                         "55. 域名")
        self.assertEqual(bot_i18n.menu_item_label("domains", "en"),
                         "55. Domains")

    def test_dispatch_and_bot_registration(self):
        from tgbot import handlers_extra
        self.assertIs(handlers_extra._DISPATCH["domains"],
                      bd.handle_domains)
        self.assertIn('pattern=r"^dom:"', _read("tgbot/bot.py"))


class TestTgDomainsFlow(TgDomainsTestCase):
    """菜单 55 一览 / 详情 / 解绑二次确认。"""

    async def test_overview_lists_bound_and_unbound(self):
        update, context = make_update(), make_context()
        await bd.handle_domains(update, context)
        text = reply_text_of(update)
        self.assertIn("www.example.com", text)
        self.assertIn("未绑定", text)
        datas = callback_datas_of(update)
        self.assertIn("dom:inst:0", datas)
        self.assertIn("dom:inst:1", datas)
        # 实例列表已存好，bd:start 下标与一览一致（复用绑定流程）。
        self.assertEqual(context.user_data["instances"][0]["id"],
                         INSTANCE_ID)

    async def test_overview_cf_not_configured_unknown(self):
        self._cf_patch.stop()
        with patch.object(bd, "_get_cf_client",
                          side_effect=_cf_error("config")):
            update, context = make_update(), make_context()
            await bd.handle_domains(update, context)
        text = reply_text_of(update)
        self.assertIn("不是未绑定", text)
        self.assertIn("未知", text)
        self.assertNotIn("→ 未绑定", text)

    async def test_instance_detail_bind_and_unbind_entries(self):
        update, context = make_update(), make_context()
        await bd.handle_domains(update, context)
        detail = make_update(callback_data="dom:inst:0")
        await bd.domains_callback(detail, context)
        self.assertIn("www.example.com", reply_text_of(detail))
        datas = callback_datas_of(detail)
        self.assertIn("bd:start:0", datas)       # 复用现有绑定流程
        self.assertIn("dom:unbind:0:0", datas)   # 解绑入口
        self.assertIn("dom:list", datas)

    async def test_unbind_two_step_confirm(self):
        update, context = make_update(), make_context()
        await bd.handle_domains(update, context)
        confirm = make_update(callback_data="dom:unbind:0:0")
        await bd.domains_callback(confirm, context)
        self.assertIn("确认解绑", reply_text_of(confirm))
        self.assertEqual(self.cf.deleted, [])  # 确认页不删
        yes = make_update(callback_data="dom:unbind_yes")
        await bd.domains_callback(yes, context)
        self.assertEqual(self.cf.deleted, [(ZONE_ID, REC_ID)])
        self.assertIn("已解绑", reply_text_of(yes))

    async def test_unbind_yes_without_pending_expired(self):
        context = make_context()
        yes = make_update(callback_data="dom:unbind_yes")
        await bd.domains_callback(yes, context)
        self.assertIn("过期", reply_text_of(yes))
        self.assertEqual(self.cf.deleted, [])


class TestCardDomainRow(unittest.TestCase):
    """v3.5：实例卡片/详情公网 IP 下方域名行。"""

    def setUp(self):
        bd.clear_domain_lookup_cache()

    def tearDown(self):
        bd.clear_domain_lookup_cache()

    def test_domains_for_public_ip_bound_unbound_unknown(self):
        cf = FakeCF(records=[
            _record(REC_ID, "app.example.com", FAKE_IP),
            _record(REC_ID_2, "www.example.com", FAKE_IP, proxied=True),
        ])
        status, fqdns = bd.domains_for_public_ip(FAKE_IP, client=cf)
        self.assertEqual(status, "ok")
        self.assertEqual(fqdns, ["app.example.com", "www.example.com"])
        bd.clear_domain_lookup_cache()
        status, fqdns = bd.domains_for_public_ip(FAKE_IP_2, client=cf)
        self.assertEqual((status, fqdns), ("ok", []))  # 未绑定
        self.assertEqual(bd.domains_for_public_ip(""), ("no_ip", []))

        class BoomCF:
            def list_zones(self):
                raise _cf_error("config")
        bd.clear_domain_lookup_cache()
        status, fqdns = bd.domains_for_public_ip(FAKE_IP, client=BoomCF())
        self.assertEqual((status, fqdns), ("unknown", []))

    def test_domains_for_public_ip_cached(self):
        cf = FakeCF(records=[])
        bd.domains_for_public_ip(FAKE_IP, client=cf)
        calls = []
        orig = cf.list_zones
        cf.list_zones = lambda: calls.append(1) or orig()
        bd.domains_for_public_ip(FAKE_IP, client=cf)
        self.assertEqual(calls, [])  # 60 秒缓存命中，不重复扫

    def test_bot_detail_domain_row_under_ip(self):
        from tgbot.services import fmt_instance_detail
        detail = {"id": INSTANCE_ID, "display-name": "e2-test",
                  "shape": "VM.Standard.E2.1.Micro",
                  "lifecycle-state": "RUNNING",
                  "availability-domain": "AD-1",
                  "time-created": "2026-11-14T14:19:44.000Z",
                  "shape-config": {"ocpus": 1, "memory-in-gbs": 1}}
        text = fmt_instance_detail(
            detail, FAKE_IP, domains=["app.example.com"],
            domain_status="ok")
        self.assertIn("域名：app.example.com", text)
        self.assertLess(text.index("公网 IP"), text.index("域名："))
        text = fmt_instance_detail(detail, FAKE_IP, domains=[],
                                   domain_status="ok")
        self.assertIn("域名：未绑定（点下方🌐绑定域名）", text)
        text = fmt_instance_detail(detail, FAKE_IP, domains=[],
                                   domain_status="unknown")
        self.assertIn("域名：未知（查不到绑定关系）", text)
        self.assertNotIn("未绑定", text)
        # 旧调用不查域名时不显示该行
        self.assertNotIn("域名：", fmt_instance_detail(detail, FAKE_IP))

    def test_web_card_domain_row_under_ip(self):
        js = _read("web/static/js/instances.js")
        self.assertIn("function domainCell(inst)", js)
        self.assertIn('"/api/domains/bindings"', js)
        self.assertIn("loadDomainBindings(force)", js)
        ip_row = js.index('tr("instances.detail_public_ip"')
        domain_row = js.index('tr("instances.detail_domain", "域名")',
                              ip_row)
        pw_row = js.index('tr("instances.detail_root_password"',
                          domain_row)
        self.assertLess(ip_row, domain_row)
        self.assertLess(domain_row, pw_row)
        self.assertIn('"/domains?instance="', js)
        self.assertIn("domain_unknown", js)
        i18n_js = _read("web/static/js/i18n.js")
        for key in ("instances.detail_domain",
                    "instances.domain_unbound",
                    "instances.domain_bind_btn",
                    "instances.domain_unknown"):
            self.assertIn(f'"{key}"', i18n_js)
        css = _read("web/static/css/base.css")
        self.assertIn(".instance-domain-item", css)


if __name__ == "__main__":
    unittest.main()
