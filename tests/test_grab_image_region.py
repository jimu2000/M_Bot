#!/usr/bin/env python3
"""镜像区域与任务区域一致性校验的单元测试（v2.32.3）。

根因：网页抢机任务 web-g22/web-g23/web-g24（圣何塞 AMD_2026-12-03）
用的镜像是新加坡的 OCID（ocid1.image.oc1.ap-singapore-1.…），
OCI 镜像是区域性的，圣何塞 launch 报 ResourceNotFound（“资源不存在”）。
修法：创建抢机任务时校验镜像 OCID 里的区域与任务区域一致，
不一致直接拒绝（400 / 不启动），不再等 launch 失败才发现。
"""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from web import tasks as web_tasks

SG_IMAGE = ("ocid1.image.oc1.ap-singapore-1."
            "aaaaaaaateoujg2zwagvxdw6vhh5gh3s3gvcoi3poqtteuv4ygy47yzqgwnq")
SJ_IMAGE = ("ocid1.image.oc1.us-sanjose-1."
            "aaaaaaaayx7gonfij3fq7dh34m7mk6jhppjx7ru3sgjs5oqe2jjvusam4rfq")
PLACEHOLDER = "ocid1.image.oc1..xxxxxxxx"


class TestImageRegion(unittest.TestCase):

    def test_parses_singapore(self):
        self.assertEqual(web_tasks.image_region(SG_IMAGE),
                         "ap-singapore-1")

    def test_parses_sanjose(self):
        self.assertEqual(web_tasks.image_region(SJ_IMAGE),
                         "us-sanjose-1")

    def test_placeholder_returns_none(self):
        self.assertIsNone(web_tasks.image_region(PLACEHOLDER))

    def test_garbage_returns_none(self):
        self.assertIsNone(web_tasks.image_region("not-an-ocid"))
        self.assertIsNone(web_tasks.image_region(""))
        self.assertIsNone(web_tasks.image_region(None))
        self.assertIsNone(web_tasks.image_region(123))

    def test_region_case_insensitive(self):
        upper = SG_IMAGE.replace("ap-singapore-1", "AP-SINGAPORE-1")
        self.assertEqual(web_tasks.image_region(upper), "ap-singapore-1")


class TestValidateImageRegion(unittest.TestCase):

    def test_matching_region_passes(self):
        # 圣何塞镜像 + 圣何塞任务：放行。
        web_tasks.validate_image_region(SJ_IMAGE, "us-sanjose-1")

    def test_mismatch_raises_naming_both_regions(self):
        # 新加坡镜像 + 圣何塞任务：拒绝，文案点明两边区域。
        with self.assertRaises(ValueError) as ctx:
            web_tasks.validate_image_region(SG_IMAGE, "us-sanjose-1")
        msg = str(ctx.exception)
        self.assertIn("ap-singapore-1", msg)
        self.assertIn("us-sanjose-1", msg)

    def test_mismatch_reversed(self):
        # 圣何塞镜像 + 新加坡任务：同样拒绝。
        with self.assertRaises(ValueError):
            web_tasks.validate_image_region(SJ_IMAGE, "ap-singapore-1")

    def test_placeholder_not_blocked(self):
        # 占位符解析不出区域，不由本函数拦（另有占位符校验）。
        web_tasks.validate_image_region(PLACEHOLDER, "us-sanjose-1")

    def test_unknown_region_not_blocked(self):
        # 任务区域为空时不拦（fail-open，避免拦住合法任务）。
        web_tasks.validate_image_region(SG_IMAGE, None)
        web_tasks.validate_image_region(SG_IMAGE, "")


class TestStartGrabTaskImageGuard(unittest.TestCase):

    def _params(self, image_id):
        return {"display_name": "AMD_2026-12-03",
                "shape": "VM.Standard.E2.1.Micro",
                "availability_domain": "amiO:US-SANJOSE-1-AD-1",
                "image_id": image_id,
                "subnet_id": "ocid1.subnet.oc1.us-sanjose-1.aaa",
                "ssh_keys_file": "/root/admin_ssh_keys.pub",
                "target_cpu": "7J13", "ocpus": 1, "memory_gb": 1}

    def test_cross_region_image_rejected_before_task_created(self):
        # 新加坡镜像 + 圣何塞客户端：start_grab_task 抛错，且不建任务。
        cli = MagicMock()
        cli.region = "us-sanjose-1"
        registry = MagicMock()
        with self.assertRaises(ValueError) as ctx:
            web_tasks.start_grab_task(registry, cli, "comp",
                                      self._params(SG_IMAGE))
        self.assertIn("ap-singapore-1", str(ctx.exception))
        registry.create.assert_not_called()

    def test_matching_region_image_starts_task(self):
        # 圣何塞镜像 + 圣何塞客户端：正常建任务、起线程。
        cli = MagicMock()
        cli.region = "us-sanjose-1"
        registry = MagicMock()
        registry.create.return_value = "web-g99"
        with patch.object(web_tasks.threading, "Thread") as mock_thread:
            task_id = web_tasks.start_grab_task(
                registry, cli, "comp", self._params(SJ_IMAGE))
        self.assertEqual(task_id, "web-g99")
        registry.create.assert_called_once()
        mock_thread.return_value.start.assert_called_once()


if __name__ == "__main__":
    unittest.main()
