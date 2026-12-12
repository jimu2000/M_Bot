import os,sys,tempfile,unittest
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from unittest.mock import patch
from tgbot import config as bot_config
from tgbot import monitoring as mon
class T(unittest.TestCase):
 def setUp(self):
  self._tmp=tempfile.TemporaryDirectory();self.addCleanup(self._tmp.cleanup)
  p=patch.object(bot_config,"DATA_DIR",self._tmp.name);p.start();self.addCleanup(p.stop)
 def test_defaults_notify_scope(self):
  cfg=mon.default_traffic_guard();self.assertTrue(cfg["notify_enabled"]);self.assertEqual(cfg["instance_ids"],[])
 def test_roundtrip_scope_dedupe(self):
  mon.save_traffic_guard({"enabled":True,"threshold_gb":500,"action":"block","notify_enabled":False,"instance_ids":["ocid1.instance.oc1..a","ocid1.instance.oc1..a","bad"]})
  cfg=mon.load_traffic_guard();self.assertEqual(cfg["instance_ids"],["ocid1.instance.oc1..a"]);self.assertFalse(cfg["notify_enabled"])
  self.assertTrue(mon.traffic_guard_in_scope(cfg,"ocid1.instance.oc1..a"));self.assertFalse(mon.traffic_guard_in_scope(cfg,"ocid1.instance.oc1..b"))
  self.assertTrue(mon.traffic_guard_in_scope({},"anything"))
 def test_auto_stop_inert_and_rejected(self):
  with self.assertRaises(ValueError): mon.add_monitor_rule({"kind":"auto_stop","threshold_gb":1})
  rules=[{"id":"r1","kind":"auto_stop","enabled":True,"threshold_gb":1,"instance_id":None}]
  inst=[{"id":"ocid1.instance.oc1..a","display-name":"a","lifecycle-state":"RUNNING"}]
  self.assertEqual(mon.evaluate_monitor_rules(rules,inst,{},used_gb=999),[])
 def test_page_is_watchdog_settings(self):
  root=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
  html=open(os.path.join(root,"web/templates/monitor.html"),encoding="utf-8").read()
  self.assertIn("流量看门狗",html);self.assertIn("guard-threshold",html);self.assertNotIn("auto_stop",html);self.assertNotIn("自动关机",html.replace("不再自动关机",""))
if __name__=="__main__":unittest.main()

class PresetHints(unittest.TestCase):
 def test_preset_levels_shared(self):
  self.assertEqual([x[0] for x in mon.TRAFFIC_GUARD_PRESET_LEVELS],[200,1024,5120,9216])
  self.assertEqual(mon.TRAFFIC_GUARD_PRESET_LEVELS[0][2],"notify")
  self.assertEqual(mon.TRAFFIC_GUARD_PRESET_LEVELS[-1][2],"block")
  self.assertIn("10TB",mon.TRAFFIC_GUARD_PRESET_LEVELS[-1][3])
 def test_page_and_bot_hints(self):
  root=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
  html=open(os.path.join(root,"web/templates/monitor.html"),encoding="utf-8").read()
  js=open(os.path.join(root,"web/static/js/monitor.js"),encoding="utf-8").read()
  bot=open(os.path.join(root,"tgbot/handlers_extra.py"),encoding="utf-8").read()
  for text in ("日常提醒（推荐）","封顶保护（推荐阻断）","10TB","guard-action-hint"):
   self.assertIn(text,html)
  self.assertIn("guard-preset",js);self.assertIn("action_hint_",js)
  self.assertIn("等级预设",bot);self.assertIn("模式后果",bot);self.assertIn("10TB/月",bot)

class InstanceStatusOnPage(unittest.TestCase):
 def test_probe_threshold_usage(self):
  from tgbot.watchdog import parse_probe_output, probe_command
  st=parse_probe_output("SCRIPT=1\nCRON=1\nMODE=1\nLIMIT_GB=9216\nUSED_GB=12.34\n")
  self.assertTrue(st["enabled"]);self.assertEqual(st["mode"],1)
  self.assertEqual(st["threshold_gb"],9216);self.assertEqual(st["used_gb"],12.34)
  self.assertIn("MONTHLY_LIMIT_GB",probe_command());self.assertIn("USED_GB",probe_command())
 def test_page_lists_instances_same_source(self):
  root=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
  html=open(os.path.join(root,"web/templates/monitor.html"),encoding="utf-8").read()
  js=open(os.path.join(root,"web/static/js/monitor.js"),encoding="utf-8").read()
  self.assertIn("每台实例看门狗状态",html);self.assertIn("guard-instances-status",html)
  self.assertIn("/api/instances?profile=",js);self.assertIn("/watchdog?profile=",js)
  self.assertIn("threshold_gb",js);self.assertIn("used_gb",js);self.assertIn("guard-summary",js)

class CustomSettings(unittest.TestCase):
 def test_parse_custom_threshold(self):
  self.assertEqual(mon.parse_custom_threshold_gb("350"),350)
  self.assertEqual(mon.parse_custom_threshold_gb("350GB"),350)
  self.assertEqual(mon.parse_custom_threshold_gb("1.5TB"),1536)
  self.assertEqual(mon.parse_custom_threshold_gb("0.5"),0.5)
  for bad in ("","0","-5","abc","inf"):
   self.assertIsNone(mon.parse_custom_threshold_gb(bad))
 def test_custom_roundtrip_echo(self):
  mon.save_traffic_guard({"enabled":True,"threshold_gb":mon.parse_custom_threshold_gb("1.5TB"),"action":"limit","notify_enabled":True,"instance_ids":["ocid1.instance.oc1..x"]})
  cfg=mon.load_traffic_guard();self.assertEqual(cfg["threshold_gb"],1536);self.assertEqual(cfg["action"],"limit")
 def test_bot_custom_and_scope_buttons(self):
  from tgbot.keyboards import traffic_guard_keyboard, traffic_guard_scope_keyboard
  kb=traffic_guard_keyboard({"enabled":True,"action":"block","threshold_gb":350,"instance_ids":[]})
  data=[b.callback_data for row in kb.inline_keyboard for b in row]
  self.assertIn("g:custom",data);self.assertIn("g:scope",data)
  self.assertIn("g:action:notify",data);self.assertIn("g:action:block",data);self.assertIn("g:action:limit",data)
  sk=traffic_guard_scope_keyboard([{"id":"ocid1.instance.oc1..x","display-name":"a"}],{"instance_ids":["ocid1.instance.oc1..x"]})
  sdata=[b.callback_data for row in sk.inline_keyboard for b in row]
  self.assertIn("g:scope:all",sdata);self.assertIn("g:scope:0",sdata);self.assertIn("g:back",sdata)
 def test_page_custom_not_locked(self):
  root=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
  html=open(os.path.join(root,"web/templates/monitor.html"),encoding="utf-8").read()
  js=open(os.path.join(root,"web/static/js/monitor.js"),encoding="utf-8").read()
  self.assertIn("不锁定",html);self.assertIn('step="any"',html)
  self.assertIn("guard-scope-check",js);self.assertIn("saved_echo",js)

class TenantAndApplyAll(unittest.TestCase):
 def test_per_tenant_independent(self):
  mon.save_traffic_guard({"enabled":True,"threshold_gb":200,"action":"notify"},profile="DEFAULT")
  mon.save_traffic_guard({"enabled":True,"threshold_gb":350,"action":"block","instance_ids":["ocid1.instance.oc1..y"]},profile="ACCOUNT2")
  mon.save_traffic_guard({"enabled":False,"threshold_gb":9216,"action":"limit"},profile="ACCOUNT3")
  self.assertEqual(mon.load_traffic_guard()["threshold_gb"],200)
  a2=mon.load_traffic_guard(profile="ACCOUNT2");self.assertEqual((a2["threshold_gb"],a2["action"]),(350,"block"))
  self.assertEqual(mon.load_traffic_guard(profile="ACCOUNT3")["action"],"limit")
  self.assertEqual(set(mon.traffic_guard_profiles()),{"ACCOUNT2","ACCOUNT3"})
  # 改默认不影响其他租户
  mon.save_traffic_guard({"enabled":True,"threshold_gb":500,"action":"limit"},profile="DEFAULT")
  self.assertEqual(mon.load_traffic_guard(profile="ACCOUNT2")["threshold_gb"],350)
 def test_apply_command(self):
  from tgbot.watchdog import apply_watchdog_settings_command
  cmd=apply_watchdog_settings_command(1536,"notify",False)
  self.assertIn("MONTHLY_LIMIT_GB = 1536",cmd);self.assertIn("OVER_LIMIT_MODE = 2",cmd)
  self.assertIn(".traffic_guard_bark.off",cmd);self.assertIn("selfheal",cmd)
  cmd2=apply_watchdog_settings_command(350,"block",True)
  self.assertIn("OVER_LIMIT_MODE = 0",cmd2)
 def test_page_tenant_and_apply_all(self):
  root=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
  html=open(os.path.join(root,"web/templates/monitor.html"),encoding="utf-8").read()
  js=open(os.path.join(root,"web/static/js/monitor.js"),encoding="utf-8").read()
  self.assertIn("profile-select",html);self.assertIn("btn-apply-all",html)
  self.assertIn("fillProfileSelect",js);self.assertIn("apply-all",js);self.assertIn("currentProfile",js)
