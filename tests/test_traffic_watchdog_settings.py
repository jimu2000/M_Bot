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
  self.assertIn('"/api/instances"',js);self.assertIn('"/watchdog"',js)
  self.assertIn("threshold_gb",js);self.assertIn("used_gb",js);self.assertIn("guard-summary",js)
