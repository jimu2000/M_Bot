#!/usr/bin/env python3
"""v3.66 回归：大阪开机误报 429 + 跨区子网。

实测场景（2026-12-30）：圣何塞账号大阪区 A1 开机，region plan 有
AD/镜像但缺 subnet_id，部署默认值回退新加坡子网，launch 报
NotAuthorizedOrNotFound；第一次报错的 opc-request-id 恰含 "429"
子串，被裸数字模式误判限流退避 60 秒，第二次才报资源不存在。
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from oci.client import (NotFoundError, QuotaExceededError,
                        RateLimitError, classify_error)
from tgbot.boot_form import deploy_region_mismatch
from web.tasks import subnet_region, validate_subnet_region

SG_SUBNET = "ocid1.subnet.oc1.ap-singapore-1.xxxxxxxx"
OSAKA_SUBNET = "ocid1.subnet.oc1.ap-osaka-1.xxxxxxxx"


class TestClassify429Trap(unittest.TestCase):
    def test_not_found_with_429_in_request_id(self):
        text = ('ServiceError: {"code": "NotAuthorizedOrNotFound", '
                '"opc-request-id": "AABB429CCDDEEFF0011", '
                '"status": 404}')
        self.assertIs(classify_error(text), NotFoundError)

    def test_quota_with_429_in_request_id(self):
        text = ('{"code": "LimitExceeded", '
                '"opc-request-id": "AA429BB", "status": 400}')
        self.assertIs(classify_error(text), QuotaExceededError)

    def test_genuine_rate_limit_still_rate_limit(self):
        self.assertIs(classify_error("TooManyRequests"), RateLimitError)
        self.assertIs(classify_error("HTTP 429"), RateLimitError)


class TestSubnetRegion(unittest.TestCase):
    def test_subnet_region_parse(self):
        self.assertEqual(subnet_region(SG_SUBNET), "ap-singapore-1")
        self.assertIsNone(subnet_region("ocid1.subnet.oc1..xxxxxxxx"))
        self.assertIsNone(subnet_region(""))
        self.assertIsNone(subnet_region(None))

    def test_validate_mismatch_raises(self):
        with self.assertRaises(ValueError):
            validate_subnet_region(SG_SUBNET, "ap-osaka-1")

    def test_validate_match_and_placeholder_pass(self):
        validate_subnet_region(OSAKA_SUBNET, "ap-osaka-1")
        validate_subnet_region("ocid1.subnet.oc1..xxxxxxxx", "ap-osaka-1")
        validate_subnet_region("", "ap-osaka-1")


class TestDeployRegionMismatchSubnet(unittest.TestCase):
    def test_ad_matches_but_subnet_cross_region(self):
        deploy = {"availability_domain": "amiO:AP-OSAKA-1-AD-1",
                  "subnet_id": SG_SUBNET}
        msg = deploy_region_mismatch(deploy, "ap-osaka-1", "API_USER_SJ")
        self.assertIsNotNone(msg)
        self.assertIn("ap-singapore-1", msg)

    def test_all_match_passes(self):
        deploy = {"availability_domain": "amiO:AP-OSAKA-1-AD-1",
                  "subnet_id": OSAKA_SUBNET}
        self.assertIsNone(
            deploy_region_mismatch(deploy, "ap-osaka-1", "API_USER_SJ"))


if __name__ == "__main__":
    unittest.main()
