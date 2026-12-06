#!/usr/bin/env python3
"""按区域解析系统镜像的单元测试（v2.37.0，修“镜像按区域”bug）。

根因：面板只存了一套新加坡镜像（web/config.py 的 IMAGE_IDS），
web / 机器人两端的 resolve_image_id() 都不管区域、直接查表；
圣何塞建 3c18g ARM 时 validate_image_region() 再拿镜像 OCID 里
的区域与任务区域比对，不一致就抛“镜像区域不匹配”，根本建不了。

修法：占位符 / 主区默认值跨区时，按所选区域现查该区域的系统
镜像（oci/images.py 的 get_region_image / resolve_region_image_id），
取指定架构创建时间最新的一条；web 端与机器人端共用同一份逻辑。

测试全部用假 OCID（形如 ocid1.image.oc1.us-sanjose-1.aaaaaaaa），
不碰网络、不建实例。
"""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from oci.images import get_region_image, resolve_region_image_id
from tgbot import boot_form as bf
from web import config as web_config
from web import tasks as web_tasks
from web.routes.create import (
    check_image_shape_match,
    resolve_image_id as web_resolve_image_id,
)

# 假镜像 OCID（只用于测试，区域 + 架构 + 新旧各不相同）。
SJ_ARM_OLD = "ocid1.image.oc1.us-sanjose-1.aaaaaaaa"
SJ_ARM_NEW = "ocid1.image.oc1.us-sanjose-1.bbbbbbbb"
SJ_X86 = "ocid1.image.oc1.us-sanjose-1.cccccccc"
SG_ARM = "ocid1.image.oc1.ap-singapore-1.dddddddd"
SG_X86 = "ocid1.image.oc1.ap-singapore-1.eeeeeeee"
PLACEHOLDER = "ocid1.image.oc1..xxxxxxxx"
COMPARTMENT = "ocid1.tenancy.oc1..testtest"


def _image(ocid, display_name, created):
    return {"id": ocid, "display-name": display_name,
            "time-created": created}


class FakeCli:
    """sdk_list_images 的替身：按 region 参数返回该区域的假镜像列表。"""

    def __init__(self, region="us-sanjose-1"):
        self.region = region
        self.calls = []
        self.by_region = {
            "us-sanjose-1": [
                _image(SJ_ARM_OLD,
                       "Canonical-Ubuntu-24.04-aarch64-2026.01.10-0",
                       "2026-01-10T00:00:00.000Z"),
                _image(SJ_ARM_NEW,
                       "Canonical-Ubuntu-24.04-aarch64-2026.02.15-0",
                       "2026-02-15T00:00:00.000Z"),
                _image(SJ_X86,
                       "Canonical-Ubuntu-24.04-x86_64-2026.02.15-0",
                       "2026-02-15T00:00:00.000Z"),
            ],
            "ap-singapore-1": [
                _image(SG_ARM,
                       "Canonical-Ubuntu-24.04-aarch64-2026.02.15-0",
                       "2026-02-15T00:00:00.000Z"),
                _image(SG_X86,
                       "Canonical-Ubuntu-24.04-x86_64-2026.02.15-0",
                       "2026-02-15T00:00:00.000Z"),
            ],
        }

    def sdk_list_images(self, compartment_id, operating_system=None,
                        operating_system_version=None, region=None):
        self.calls.append({
            "compartment_id": compartment_id,
            "operating_system": operating_system,
            "operating_system_version": operating_system_version,
            "region": region,
        })
        return list(self.by_region.get(region or "", []))


class TestGetRegionImage(unittest.TestCase):

    def test_sanjose_arm_returns_newest_sanjose_aarch64(self):
        # 圣何塞 ARM：取到圣何塞的 aarch64 最新镜像（不是旧的）。
        cli = FakeCli()
        image_id = get_region_image(cli, COMPARTMENT, "us-sanjose-1",
                                    "aarch64")
        self.assertEqual(image_id, SJ_ARM_NEW)
        self.assertEqual(cli.calls[0]["region"], "us-sanjose-1")
        self.assertEqual(cli.calls[0]["operating_system"],
                         "Canonical Ubuntu")
        self.assertEqual(cli.calls[0]["operating_system_version"], "24.04")

    def test_singapore_arm_returns_singapore(self):
        # 新加坡 ARM 仍取新加坡的镜像。
        cli = FakeCli()
        self.assertEqual(
            get_region_image(cli, COMPARTMENT, "ap-singapore-1",
                             "aarch64"),
            SG_ARM)

    def test_sanjose_x86(self):
        # x86 同理：圣何塞取圣何塞的 x86_64 镜像。
        cli = FakeCli()
        self.assertEqual(
            get_region_image(cli, COMPARTMENT, "us-sanjose-1", "x86_64"),
            SJ_X86)

    def test_unmarked_name_defaults_to_x86_64(self):
        # OCI 的 x86_64 镜像名里不带架构后缀（如
        # Canonical-Ubuntu-24.04-2026.11.05-0），只有 aarch64 才带
        # 后缀：无后缀的按默认 x86_64 计入（.160 只读验证实测）。
        cli = FakeCli()
        cli.by_region["us-sanjose-1"] = [
            _image("ocid1.image.oc1.us-sanjose-1.ffffffff",
                   "Canonical-Ubuntu-24.04-2026.11.05-0",
                   "2026-11-12T16:46:21.957000+00:00"),
        ]
        self.assertEqual(
            get_region_image(cli, COMPARTMENT, "us-sanjose-1", "x86_64"),
            "ocid1.image.oc1.us-sanjose-1.ffffffff")
        with self.assertRaises(ValueError):
            get_region_image(cli, COMPARTMENT, "us-sanjose-1", "aarch64")

    def test_empty_list_raises_naming_region_arch_version(self):
        # 列不到镜像时抛错，文案写明区域、架构、操作系统版本。
        cli = FakeCli()
        cli.by_region["us-sanjose-1"] = []
        with self.assertRaises(ValueError) as ctx:
            get_region_image(cli, COMPARTMENT, "us-sanjose-1", "aarch64")
        msg = str(ctx.exception)
        self.assertIn("us-sanjose-1", msg)
        self.assertIn("aarch64", msg)
        self.assertIn("24.04", msg)

    def test_arch_mismatch_raises(self):
        # 该区域只有 x86 镜像、要 aarch64 时抛错（不拿错架构顶上）。
        cli = FakeCli()
        cli.by_region["us-sanjose-1"] = [
            _image(SJ_X86, "Canonical-Ubuntu-24.04-x86_64-2026.02.15-0",
                   "2026-02-15T00:00:00.000Z"),
        ]
        with self.assertRaises(ValueError):
            get_region_image(cli, COMPARTMENT, "us-sanjose-1", "aarch64")

    def test_unknown_arch_raises(self):
        cli = FakeCli()
        with self.assertRaises(ValueError):
            get_region_image(cli, COMPARTMENT, "us-sanjose-1", "arm64")


class TestResolveRegionImageId(unittest.TestCase):

    def test_live_lookup_wins_over_fallback(self):
        # 现查成功时用现查结果，不用 fallback。
        cli = FakeCli()
        self.assertEqual(
            resolve_region_image_id(cli, COMPARTMENT, "us-sanjose-1",
                                    "aarch64",
                                    fallback_image_id=SG_ARM),
            SJ_ARM_NEW)

    def test_cross_region_fallback_rejected(self):
        # 查不到、fallback 是异区（新加坡）OCID 时拒绝回落、抛错：
        # 静默回落到新加坡镜像正是本次 bug。
        cli = FakeCli()
        cli.by_region["us-sanjose-1"] = []
        with self.assertRaises(ValueError):
            resolve_region_image_id(cli, COMPARTMENT, "us-sanjose-1",
                                    "aarch64",
                                    fallback_image_id=SG_ARM)

    def test_same_region_fallback_accepted(self):
        # 查不到、fallback 是同区域的有效 OCID 时用 fallback。
        cli = FakeCli()
        cli.by_region["us-sanjose-1"] = []
        self.assertEqual(
            resolve_region_image_id(cli, COMPARTMENT, "us-sanjose-1",
                                    "aarch64",
                                    fallback_image_id=SJ_ARM_OLD),
            SJ_ARM_OLD)

    def test_placeholder_fallback_rejected(self):
        # fallback 是占位符时同样拒绝（不是有效 OCID）。
        cli = FakeCli()
        cli.by_region["us-sanjose-1"] = []
        with self.assertRaises(ValueError):
            resolve_region_image_id(cli, COMPARTMENT, "us-sanjose-1",
                                    "aarch64",
                                    fallback_image_id=PLACEHOLDER)


class TestResolvedImagePassesValidation(unittest.TestCase):

    def test_validate_region_passes_for_resolved_sanjose_image(self):
        # 新解析出的圣何塞镜像 + 圣何塞任务：validate 不再报错。
        cli = FakeCli()
        image_id = get_region_image(cli, COMPARTMENT, "us-sanjose-1",
                                    "aarch64")
        web_tasks.validate_image_region(image_id, "us-sanjose-1")

    def test_validate_region_still_rejects_singapore_image(self):
        # 对照：新加坡镜像 + 圣何塞任务仍拒绝（校验本身没被绕过）。
        with self.assertRaises(ValueError):
            web_tasks.validate_image_region(SG_ARM, "us-sanjose-1")


class TestWebResolveImageId(unittest.TestCase):

    def test_placeholder_cross_region_uses_live_lookup(self):
        # Web 端：表里只有新加坡镜像、区域选圣何塞时，现查圣何塞镜像。
        cli = FakeCli()
        with patch.dict(web_config.IMAGE_IDS, {"aarch64": SG_ARM}):
            image_id = web_resolve_image_id(
                "ocid1.image.oc1..xxxxxxxx-aarch64",
                region="us-sanjose-1", cli=cli,
                compartment_id=COMPARTMENT)
        self.assertEqual(image_id, SJ_ARM_NEW)

    def test_same_region_uses_table_without_oci_call(self):
        # 表里已有同区域镜像时直接用表，不调 OCI。
        cli = FakeCli()
        with patch.dict(web_config.IMAGE_IDS, {"aarch64": SG_ARM}):
            image_id = web_resolve_image_id(
                "ocid1.image.oc1..xxxxxxxx-aarch64",
                region="ap-singapore-1", cli=cli,
                compartment_id=COMPARTMENT)
        self.assertEqual(image_id, SG_ARM)
        self.assertEqual(cli.calls, [])

    def test_no_region_keeps_old_table_behavior(self):
        # 不传 region 时保持旧行为：查表返回，不调 OCI。
        cli = FakeCli()
        with patch.dict(web_config.IMAGE_IDS, {"aarch64": SG_ARM}):
            image_id = web_resolve_image_id(
                "ocid1.image.oc1..xxxxxxxx-aarch64")
        self.assertEqual(image_id, SG_ARM)
        self.assertEqual(cli.calls, [])

    def test_real_ocid_passthrough(self):
        # 真实 OCID 直传：原样返回（区域校验在下游）。
        cli = FakeCli()
        self.assertEqual(
            web_resolve_image_id(SJ_ARM_NEW, region="us-sanjose-1",
                                 cli=cli, compartment_id=COMPARTMENT),
            SJ_ARM_NEW)
        self.assertEqual(cli.calls, [])


class TestBotResolveImageId(unittest.TestCase):

    def _deploy(self, image_aarch64):
        return {
            "availability_domain": "wgwP:US-SANJOSE-1-AD-1",
            "subnet_id": "ocid1.subnet.oc1.us-sanjose-1.testtest",
            "ssh_keys_file": "/root/admin_ssh_keys.pub",
            "image_aarch64": image_aarch64,
            "image_x86_64": SG_X86,
            "ol_aarch64": PLACEHOLDER,
            "ol_x86_64": PLACEHOLDER,
        }

    def _form(self):
        return {"cpu": "arm", "os": "ubuntu"}

    def test_cross_region_deploy_uses_live_lookup(self):
        # 机器人端：deploy 是新加坡镜像、区域是圣何塞时，现查圣何塞镜像。
        cli = FakeCli()
        image_id, error = bf.resolve_image_id(
            self._form(), self._deploy(SG_ARM),
            region="us-sanjose-1", cli=cli, compartment_id=COMPARTMENT)
        self.assertIsNone(error)
        self.assertEqual(image_id, SJ_ARM_NEW)

    def test_no_region_keeps_old_behavior(self):
        # 没配 region 时用主区行为：deploy 的新加坡镜像原样返回。
        cli = FakeCli()
        image_id, error = bf.resolve_image_id(
            self._form(), self._deploy(SG_ARM), cli=cli,
            compartment_id=COMPARTMENT)
        self.assertIsNone(error)
        self.assertEqual(image_id, SG_ARM)
        self.assertEqual(cli.calls, [])

    def test_placeholder_no_cli_keeps_old_error(self):
        # deploy 未配置、又没给 cli 时保持旧报错文案。
        _, error = bf.resolve_image_id(
            self._form(), self._deploy(PLACEHOLDER))
        self.assertIn("MBOT_IMAGE_AARCH64", error)


class TestStartGrabTaskResolvesPlaceholder(unittest.TestCase):

    def _params(self, image_id):
        return {"display_name": "ARM_2026-12-06",
                "shape": "VM.Standard.A1.Flex",
                "availability_domain": "wgwP:US-SANJOSE-1-AD-1",
                "image_id": image_id,
                "subnet_id": "ocid1.subnet.oc1.us-sanjose-1.testtest",
                "ssh_keys_file": "/root/admin_ssh_keys.pub",
                "target_cpu": None, "ocpus": 3, "memory_gb": 18}

    def test_placeholder_resolved_before_validation(self):
        # start_grab_task 收到架构占位符时，按 cli.region 解析成该区
        # 镜像再校验：圣何塞 3c18g ARM 不再报“镜像区域不匹配”。
        cli = FakeCli(region="us-sanjose-1")
        registry = MagicMock()
        registry.create.return_value = "web-g99"
        with patch.object(web_tasks.threading, "Thread") as mock_thread:
            with patch.dict(web_config.IMAGE_IDS, {"aarch64": SG_ARM}):
                task_id = web_tasks.start_grab_task(
                    registry, cli, COMPARTMENT,
                    self._params("ocid1.image.oc1..xxxxxxxx-aarch64"))
        self.assertEqual(task_id, "web-g99")
        thread_kwargs = mock_thread.call_args.kwargs
        thread_params = thread_kwargs["args"][4]
        self.assertEqual(thread_params["image_id"], SJ_ARM_NEW)


class TestPanelFlowSanjoseArm(unittest.TestCase):
    """面板流程验证（不建机）：圣何塞 + 3c18g ARM 场景，用 mock cli
    跑一遍 web 端 resolve + 镜像区域校验，证明走到校验通过那一步。
    全程只调 sdk_list_images，不调 launch、不建实例。"""

    def test_sanjose_3c18g_arm_reaches_image_validation(self):
        cli = FakeCli(region="us-sanjose-1")
        with patch.dict(web_config.IMAGE_IDS, {"aarch64": SG_ARM}):
            image_id = web_resolve_image_id(
                "ocid1.image.oc1..xxxxxxxx-aarch64",
                region="us-sanjose-1", cli=cli,
                compartment_id=COMPARTMENT)
        # 镜像架构与形状匹配（A1.Flex 要 aarch64），区域校验通过。
        check_image_shape_match("VM.Standard.A1.Flex", "aarch64")
        web_tasks.validate_image_region(image_id, "us-sanjose-1")
        self.assertEqual(image_id, SJ_ARM_NEW)
        # 只查过镜像列表，没调过 launch（FakeCli 根本没有 launch 方法，
        # 且 sdk_list_images 只被调了一次）。
        self.assertFalse(hasattr(cli, "launch_instance"))
        self.assertEqual(len(cli.calls), 1)


if __name__ == "__main__":
    unittest.main()
