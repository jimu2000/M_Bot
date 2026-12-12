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
