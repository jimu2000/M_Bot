#!/usr/bin/env python3
"""batch C (oci) shadow 双跑差分：真实 Python 调用点三态比对。

对 batch21/22/24/27/30/31/32/34/35/37/38 已接线的 42 个 op，
逐例在 off / shadow / on 三态调用生产函数（假 cli，合成
OCID/IP），断言返回值（含异常类型+文案、写操作执行次数）
完全一致；shadow 必须真的与 Rust 比较（compared 逐例 +>=1，
mismatch/invalid_result/run_failed 全程为 0），on 必须真的由
Rust 服务（served 逐例 +>=1）。守卫输入（语义差异只走
Python 的形态）标注 expect_rust=False，断言不触发 Rust。
未接线 op 抽样断言 on 态也不执行 Rust。

用法（先构建十一个 crate）：
  export PATH=$HOME/.cargo/bin:$PATH
  for d in 21 22 24 27 30 31 32 34 35 37 38; do
    cargo build --release --offline \\
      --manifest-path rust/batch$d-core/Cargo.toml; done
  python3 rust/oci_shadow_differential.py
"""
import hashlib
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.pop("MBOT_RUST_EXEC", None)
os.environ.pop("MBOT_RUST_EXEC_MODULES", None)
os.environ.pop("MBOT_IAM_PROFILE_ALLOWLIST", None)

import rust_bridge  # noqa: E402

CASES = []  # (op, name, fn, expect_rust)
MODULES = ("batch21,batch22,batch24,batch27,batch30,batch31,"
           "batch32,batch34,batch35,batch37,batch38")
PROT = {"ocid1.user.oc1..admin1234"}


def case(op, name, fn, expect_rust=True):
    CASES.append((op, name, fn, expect_rust))


def capture(fn):
    try:
        return ("ok", fn())
    except Exception as exc:  # noqa: BLE001 - 差分比对异常形态
        return ("err", type(exc).__name__, str(exc))


class FakeCli:
    """合成假 cli：记录写调用次数，读接口返回固定合成数据。"""

    def __init__(self):
        self.runs = []

    def run(self, args):
        self.runs.append(list(args))
        return {"data": {"id": "ocid1.instance.oc1..fake1"}}

    def sdk_list_images(self, compartment, os_name, os_version,
                        region=None):
        return [
            {"display-name": "Canonical-Ubuntu-24.04-aarch64-2026.01",
             "id": "ocid1.image.oc1.ap-singapore-1.old",
             "time-created": "2026-01-01T00:00:00Z"},
            {"display-name": "Canonical-Ubuntu-24.04-aarch64-2026.02",
             "id": "ocid1.image.oc1.ap-singapore-1.new",
             "time-created": "2026-02-01T00:00:00Z"},
            {"display-name": "Canonical-Ubuntu-24.04-2026.03",
             "id": "ocid1.image.oc1.ap-singapore-1.x86",
             "time-created": "2026-03-01T00:00:00Z"},
        ]

    def sdk_list_boot_volume_backups(self, compartment,
                                     boot_volume_id=None):
        return [
            {"id": "bk2", "display-name": "second",
             "boot-volume-id": "vol1", "size-in-gbs": 47,
             "lifecycle-state": "AVAILABLE", "type": "FULL",
             "time-created": "2026-01-02T00:00:00Z"},
            {"id": "bk1", "display-name": "first",
             "boot-volume-id": "vol1", "size-in-gbs": 47,
             "lifecycle-state": "TERMINATED", "type": "FULL",
             "time-created": "2026-01-01T00:00:00Z"},
            {"id": "bk3", "display-name": "third",
             "boot-volume-id": "vol2", "size-in-gbs": 50,
             "lifecycle-state": "AVAILABLE", "type": "INCREMENTAL"},
        ]

    def sdk_list_volumes(self, compartment):
        return [{"id": "vol1", "display-name": "data",
                 "size-in-gbs": 50, "lifecycle-state": "AVAILABLE",
                 "extra": 1}]

    def sdk_list_boot_volumes(self, compartment):
        return [
            {"id": "vol1", "display-name": "boot-a",
             "size-in-gbs": 50, "lifecycle-state": "AVAILABLE",
             "availability-domain": "AD-1",
             "time-created": "2026-01-01T00:00:00Z"},
            {"id": "vol2", "display-name": "boot-b",
             "size-in-gbs": 47, "lifecycle-state": "AVAILABLE",
             "availability-domain": "AD-1",
             "time-created": "2026-01-02T00:00:00Z"},
            {"id": "vol3", "display-name": "gone",
             "size-in-gbs": 99, "lifecycle-state": "TERMINATED",
             "availability-domain": "AD-1"},
        ]

    def sdk_list_boot_volume_attachments(self, compartment, ad):
        return [{"id": "att1", "boot-volume-id": "vol1",
                 "instance-id": "ocid1.instance.oc1..fake1",
                 "lifecycle-state": "ATTACHED"}]

    def sdk_list_vnics(self, instance_id, compartment_id=None):
        return [{"id": "vnic1", "display-name": "primary",
                 "public-ip": "203.0.113.7", "private-ip": "10.0.0.7",
                 "is-primary": True, "extra": "x"}]


def _cases():
    from oci import (boot_backup, client, email, iam_authz,
                     iam_profile_binding, images, instance, network,
                     objectstorage, protected_admins, public_ip_ranges,
                     rescue, volume)

    # batch21
    data = {"regions": [{"region": "ap-singapore-1", "cidrs": [
        {"cidr": "203.0.113.0/24", "tags": ["OCI"]},
        {"cidr": "198.51.100.0/24", "tags": ["OTHER"]},
        {"cidr": "2001:db8::/32", "tags": ["OCI"]},
        {"cidr": "203.0.113.0/24", "tags": ["OCI", "X"]}]}]}
    case("batch21/extract_segments", "hit",
         lambda: public_ip_ranges._extract_segments(
             data, "ap-singapore-1"))
    case("batch21/extract_segments", "miss",
         lambda: public_ip_ranges._extract_segments(data, "us-x-1"))
    case("batch21/is_valid_user_ocid", "ok",
         lambda: protected_admins.is_valid_user_ocid(
             " ocid1.user.oc1..fake1 "))
    case("batch21/is_valid_user_ocid", "bad",
         lambda: protected_admins.is_valid_user_ocid(
             "ocid1.tenancy.oc1..fake1"))
    case("batch21/is_valid_user_ocid", "none",
         lambda: protected_admins.is_valid_user_ocid(None))
    case("batch21/short_ocid", "long",
         lambda: protected_admins.short_ocid(
             "ocid1.user.oc1..abcd1234"))
    case("batch21/short_ocid", "short",
         lambda: protected_admins.short_ocid("ab"))
    case("batch21/is_protected_admin", "hit",
         lambda: protected_admins.is_protected_admin(
             "ocid1.user.oc1..admin1234", PROT))
    case("batch21/is_protected_admin", "miss",
         lambda: protected_admins.is_protected_admin(
             "ocid1.user.oc1..other", PROT))
    case("batch21/require_not_protected", "blocked",
         lambda: protected_admins.require_not_protected_admin(
             "ocid1.user.oc1..admin1234", PROT))
    case("batch21/require_not_protected", "allowed",
         lambda: protected_admins.require_not_protected_admin(
             "ocid1.user.oc1..other", PROT))

    # batch22
    case("batch22/ocid_region", "ok",
         lambda: images._ocid_region(
             "ocid1.image.oc1.AP-SINGAPORE-1.aaaa"))
    case("batch22/ocid_region", "placeholder",
         lambda: images._ocid_region("ocid1.image.oc1..xxxxxxxx"))
    case("batch22/arch_from_name", "arm",
         lambda: instance.image_arch_from_name("Ubuntu-aarch64-24"))
    case("batch22/arch_from_name", "x86",
         lambda: instance.image_arch_from_name("Ubuntu-amd64-24"))
    case("batch22/arch_from_name", "none",
         lambda: instance.image_arch_from_name("Ubuntu-24.04"))
    case("batch22/select_region_image", "arm-latest",
         lambda: images.get_region_image(
             FakeCli(), "comp", "ap-singapore-1", "aarch64"))
    case("batch22/select_region_image", "x86-default",
         lambda: images.get_region_image(
             FakeCli(), "comp", "ap-singapore-1", "x86_64"))

    class EmptyCli(FakeCli):
        def sdk_list_images(self, *a, **k):
            return []

    case("batch22/resolve_fallback", "same-region",
         lambda: images.resolve_region_image_id(
             EmptyCli(), "comp", "ap-singapore-1", "aarch64",
             "ocid1.image.oc1.ap-singapore-1.fallback"))
    case("batch22/resolve_fallback", "cross-region-blocked",
         lambda: images.resolve_region_image_id(
             EmptyCli(), "comp", "ap-singapore-1", "aarch64",
             "ocid1.image.oc1.us-chicago-1.fallback"))

    # batch24 authorize (IAM write guard)
    case("batch24/authorize", "super-read-protected",
         lambda: iam_authz.authorize_iam_action(
             "ocid1.user.oc1..admin1234", "view_user",
             "ocid1.user.oc1..admin1234", protected_ocids=PROT))
    case("batch24/authorize", "super-write-protected-blocked",
         lambda: iam_authz.authorize_iam_action(
             "ocid1.user.oc1..admin1234", "delete_user",
             "ocid1.user.oc1..admin1234", protected_ocids=PROT))
    case("batch24/authorize", "readonly-delete-denied",
         lambda: iam_authz.authorize_iam_action(
             "ocid1.user.oc1..other", "delete_user",
             "ocid1.user.oc1..target", protected_ocids=PROT,
             roles={"ocid1.user.oc1..other": "readonly"}))
    case("batch24/authorize", "iam-admin-group-blocked",
         lambda: iam_authz.authorize_iam_action(
             "ocid1.user.oc1..other", "add_to_group",
             "ocid1.user.oc1..target", group_name="Administrators",
             protected_ocids=PROT,
             roles={"ocid1.user.oc1..other": "iam_admin"}))
    case("batch24/authorize", "billing-readonly",
         lambda: iam_authz.authorize_billing_read(
             "ocid1.user.oc1..other", protected_ocids=PROT,
             roles={"ocid1.user.oc1..other": "readonly"}))

    # batch27
    case("batch27/list_backups", "default",
         lambda: [b["id"] for b in
                  boot_backup.list_boot_volume_backups(
                      FakeCli(), "comp")])
    case("batch27/list_backups", "include-terminated",
         lambda: [b["id"] for b in
                  boot_backup.list_boot_volume_backups(
                      FakeCli(), "comp", include_terminated=True)])
    case("batch27/validate_backup_type", "lower",
         lambda: boot_backup.validate_backup_type("full"))
    case("batch27/validate_backup_type", "bad",
         lambda: boot_backup.validate_backup_type("snapshot"))

    # batch30
    case("batch30/is_valid_email", "ok",
         lambda: email.is_valid_email(" a@example.com "))
    case("batch30/is_valid_email", "bad",
         lambda: email.is_valid_email("a@example"))
    case("batch30/is_valid_domain", "ok",
         lambda: email.is_valid_domain("mail.example.com"))
    case("batch30/is_valid_domain", "bad-label",
         lambda: email.is_valid_domain("-bad.example.com"))
    case("batch30/smtp_host", "ok",
         lambda: email.smtp_host_for_region(" ap-singapore-1 "))
    case("batch30/smtp_host", "empty",
         lambda: email.smtp_host_for_region(""))

    # batch31
    case("batch31/parse_allowlist", "list",
         lambda: iam_profile_binding.parse_profile_allowlist(
             "DEFAULT, ACCOUNT2 ,,ACCOUNT3"))
    case("batch31/parse_allowlist", "empty",
         lambda: iam_profile_binding.parse_profile_allowlist(" , "))
    case("batch31/bound_profile", "default-in-list",
         lambda: iam_profile_binding.server_bound_profile(
             "ACCOUNT2", ["DEFAULT", "ACCOUNT2"]))
    case("batch31/bound_profile", "first",
         lambda: iam_profile_binding.server_bound_profile(
             "OTHER", ["DEFAULT", "ACCOUNT2"]))
    case("batch31/profile_allowed", "denied",
         lambda: iam_profile_binding.is_profile_allowed(
             "OTHER", ["DEFAULT"], None))
    case("batch31/profile_allowed", "empty-allowed",
         lambda: iam_profile_binding.is_profile_allowed(
             "", ["DEFAULT"], None))
    case("batch31/resolve_profile", "denied",
         lambda: iam_profile_binding.resolve_data_profile(
             "OTHER", "DEFAULT", ["DEFAULT"], None))
    case("batch31/resolve_profile", "bound",
         lambda: iam_profile_binding.resolve_data_profile(
             "", "DEFAULT", None, ["ACCOUNT2"]))
    case("batch31/validate_bucket_name", "ok",
         lambda: objectstorage._validate_bucket_name("my-bucket.1"))
    case("batch31/validate_bucket_name", "bad",
         lambda: objectstorage._validate_bucket_name("-Bad"))

    # batch32 (write guards count cli.run executions)
    case("batch32/simplify_volumes", "list",
         lambda: volume.list_volumes(FakeCli(), "comp"))
    case("batch32/simplify_attachments", "with-id",
         lambda: volume.list_boot_volume_attachments(
             FakeCli(), "comp", "AD-1", include_id=True))
    case("batch32/simplify_attachments", "without-id",
         lambda: volume.list_boot_volume_attachments(
             FakeCli(), "comp", "AD-1"))
    case("batch32/orphan_volumes", "filter",
         lambda: [v["id"] for v in
                  volume.list_orphan_boot_volumes(FakeCli(), "comp")])
    case("batch32/total_gb", "sum",
         lambda: volume.total_boot_volume_gb(FakeCli(), "comp"))

    def resize(size):
        def run():
            cli = FakeCli()
            try:
                volume.resize_boot_volume(cli, "vol1", size)
                return ("ok", len(cli.runs))
            except Exception as exc:  # noqa: BLE001
                return ("err", type(exc).__name__, str(exc),
                        len(cli.runs))
        return run
    case("batch32/validate_resize", "underscore", resize("1_000"))
    case("batch32/validate_resize", "zero-blocked", resize(0))
    case("batch32/validate_resize", "float", resize(50.9))

    def vpus(value):
        def run():
            cli = FakeCli()
            try:
                volume.update_boot_volume_vpus(cli, "vol1", value)
                return ("ok", len(cli.runs))
            except Exception as exc:  # noqa: BLE001
                return ("err", type(exc).__name__, str(exc),
                        len(cli.runs))
        return run
    case("batch32/validate_vpus", "ok", vpus("20"))
    case("batch32/validate_vpus", "bad-tier", vpus(15))
    case("batch32/validate_vpus", "not-int", vpus("x"))

    # batch34
    items = [{"id": "i1", "display-name": "a",
              "shape": "VM.Standard.A1.Flex",
              "lifecycle-state": "RUNNING",
              "time-created": "2026-01-01T00:00:00Z",
              "shape-config": {"ocpus": 2, "memory-in-gbs": 12},
              "extra": 1}]
    case("batch34/slim_instances", "plain",
         lambda: instance.slim_instances(items))
    case("batch34/slim_instances", "shape-config",
         lambda: instance.slim_instances(
             items, include_shape_config=True))

    def rename(name):
        def run():
            cli = FakeCli()
            try:
                instance.rename_instance(cli, "i1", name)
                return ("ok", len(cli.runs), cli.runs)
            except Exception as exc:  # noqa: BLE001
                return ("err", type(exc).__name__, str(exc),
                        len(cli.runs))
        return run
    case("batch34/validate_rename", "ok", rename(" new-name "))
    case("batch34/validate_rename", "empty-blocked", rename("  "))
    case("batch34/validate_rename", "cjk", rename("新加坡一号"))

    def resize_inst(ocpus, mem):
        def run():
            cli = FakeCli()
            try:
                instance.resize_instance(cli, "i1", ocpus, mem)
                return ("ok", len(cli.runs), cli.runs)
            except Exception as exc:  # noqa: BLE001
                return ("err", type(exc).__name__, str(exc),
                        len(cli.runs))
        return run
    case("batch34/validate_resize", "ok", resize_inst(2, 12))
    case("batch34/validate_resize", "zero-blocked", resize_inst(0, 12))
    case("batch34/validate_resize", "bool-blocked",
         resize_inst(True, 12))

    # batch35
    case("batch35/parse_tftp_node", "ipv4",
         lambda: rescue._parse_tftp_node(" 203.0.113.7 "))
    case("batch35/parse_tftp_node", "hostname",
         lambda: rescue._parse_tftp_node("example.com"))
    case("batch35/parse_tftp_node", "ipv6",
         lambda: rescue._parse_tftp_node("2001:db8::1"))
    case("batch35/volume_quota", "fits",
         lambda: rescue.check_volume_quota(FakeCli(), "comp", 47))
    case("batch35/volume_quota", "over",
         lambda: rescue.check_volume_quota(FakeCli(), "comp", 150))
    case("batch35/delete_safety", "source",
         lambda: rescue.check_delete_volume_safety(
             FakeCli(), "comp", "vol1"))
    case("batch35/delete_safety", "not-source",
         lambda: rescue.check_delete_volume_safety(
             FakeCli(), "comp", "vol9"))

    def delete(confirm, allow):
        def run():
            cli = FakeCli()
            try:
                result = rescue.delete_boot_volume_guarded(
                    cli, "comp", "vol1", confirm=confirm,
                    allow_backup_source=allow)
                return ("ok", result, len(cli.runs))
            except Exception as exc:  # noqa: BLE001
                return ("err", type(exc).__name__, str(exc),
                        len(cli.runs))
        return run
    case("batch35/delete_guard", "unconfirmed", delete(False, False))
    case("batch35/delete_guard", "source-blocked", delete(True, False))
    case("batch35/delete_guard", "allowed", delete(True, True))
    case("batch35/infer_arch", "a1-shape",
         lambda: rescue._infer_arch(None, "VM.Standard.A1.Flex"))
    case("batch35/infer_arch", "explicit",
         lambda: rescue._infer_arch("amd64", None))
    case("batch35/infer_arch", "unknown",
         lambda: rescue._infer_arch(None, "VM.Custom"))

    # batch37
    case("batch37/simplify_vnics", "list",
         lambda: network.list_vnics(FakeCli(), "i1"))
    case("batch37/has_default_ipv6_route", "hit",
         lambda: network._has_ipv6_default_route(
             [{"destination": "::/0",
               "destination-type": "CIDR_BLOCK"}]))
    case("batch37/has_default_ipv6_route", "miss",
         lambda: network._has_ipv6_default_route(
             [{"destination": "0.0.0.0/0"}]))
    case("batch37/has_ipv6_egress", "all",
         lambda: network._has_ipv6_egress_rule(
             [{"destination": "::/0", "protocol": "all"}]))
    case("batch37/has_ipv6_egress", "numeric-zero",
         lambda: network._has_ipv6_egress_rule(
             [{"destination": "::/0", "protocol": 0}]))
    case("batch37/pick_free_64", "first-free",
         lambda: network._pick_free_ipv6_64(
             ["2001:db8::/56"], ["2001:db8::/64"]))
    case("batch37/pick_free_64", "none",
         lambda: network._pick_free_ipv6_64(["bad"], []))
    case("batch37/ip_matches_prefix", "dotted",
         lambda: network.ip_matches_prefix("203.0.113.7", "203.0.113"))
    case("batch37/ip_matches_prefix", "cidr",
         lambda: network.ip_matches_prefix(
             "203.0.113.7", "203.0.113.0/24"))
    case("batch37/ip_matches_prefix", "bad-cidr",
         lambda: network.ip_matches_prefix("203.0.113.7", "bad/24"))
    case("batch37/ip_matches_prefix", "version-mismatch",
         lambda: network.ip_matches_prefix(
             "2001:db8::1", "203.0.0.0/24"))
    case("batch37/ip_matches_prefix", "none-prefix",
         lambda: network.ip_matches_prefix("203.0.113.7", None))

    # batch38
    case("batch38/sanitize_error", "redact",
         lambda: client.sanitize_error_text(
             "failed ocid1.user.oc1..fake1234 from 203.0.113.7"))
    case("batch38/sanitize_error", "cjk",
         lambda: client.sanitize_error_text(
             "错误 ocid1.instance.oc1..fake 来自 203.0.113.7 失败"))
    case("batch38/classified_message", "capacity",
         lambda: client._classified_message(
             client.OutOfCapacityError))
    case("batch38/classified_message", "unknown",
         lambda: client._classified_message(ValueError))
    case("batch38/validate_proxy", "ok",
         lambda: client.validate_proxy_url("http://203.0.113.1:8080"))
    case("batch38/validate_proxy", "userinfo-blocked",
         lambda: client.validate_proxy_url(
             "http://user@203.0.113.1:8080"))
    case("batch38/validate_proxy", "bad-scheme",
         lambda: client.validate_proxy_url("ftp://203.0.113.1"))

    # 守卫例：只走 Python，断言不触发 Rust
    case("batch21/is_valid_user_ocid", "unicode-space-guarded",
         lambda: protected_admins.is_valid_user_ocid(
             "ocid1.user.oc1..fake "), expect_rust=False)
    case("batch30/is_valid_email", "unicode-guarded",
         lambda: email.is_valid_email("用户@example.com"),
         expect_rust=False)
    case("batch34/validate_rename", "unicode-space-guarded",
         lambda: rename(" name ")(), expect_rust=False)
    case("batch37/ip_matches_prefix", "double-dot-guarded",
         lambda: network.ip_matches_prefix(
             "203.0.113.7", "203.0.113.."), expect_rust=False)
    case("batch38/sanitize_error", "cjk-adjacent-guarded",
         lambda: client.sanitize_error_text("来自203.0.113.7"),
         expect_rust=False)


def setup_binaries():
    tmp = tempfile.mkdtemp(prefix="mbot-rust-bin-oci-")
    bin_dir = os.path.join(tmp, "rust-bin")
    os.makedirs(bin_dir)
    os.chmod(bin_dir, 0o755)
    lines = []
    for name in MODULES.split(","):
        src = os.path.join(ROOT, "rust", name + "-core", "target",
                           "release", "mbot-" + name + "-core")
        if not os.path.isfile(src):
            raise SystemExit(
                "missing %s; build first: cargo build --release "
                "--offline --manifest-path rust/%s-core/Cargo.toml"
                % (src, name))
        dst = os.path.join(bin_dir, name + "-core")
        shutil.copyfile(src, dst)
        os.chmod(dst, 0o755)
        with open(dst, "rb") as fh:
            lines.append("%s  %s" % (
                hashlib.sha256(fh.read()).hexdigest(),
                name + "-core"))
    with open(os.path.join(bin_dir, "SHA256SUMS"), "w") as fh:
        fh.write("\n".join(lines) + "\n")
    rust_bridge._INSTALL_ROOT = tmp
    return tmp


def main():
    _cases()
    tmp = setup_binaries()
    failures = []
    compared = served = 0
    try:
        for op, name, fn, expect_rust in CASES:
            results = {}
            for mode in ("off", "shadow", "on"):
                os.environ["MBOT_RUST_EXEC"] = mode
                os.environ["MBOT_RUST_EXEC_MODULES"] = MODULES
                rust_bridge._shadow_last[0] = 0.0
                rust_bridge._breaker["fails"] = 0
                rust_bridge._breaker["open_until"] = 0.0
                before_shadow = rust_bridge.shadow_stats()
                before_on = rust_bridge.on_stats()
                results[mode] = capture(fn)
                if mode == "shadow":
                    after = rust_bridge.shadow_stats()
                    delta = after["compared"] \
                        - before_shadow["compared"]
                    compared += delta
                    if expect_rust and delta < 1:
                        failures.append(
                            "%s/%s shadow compared delta=%d"
                            % (op, name, delta))
                    if not expect_rust and delta != 0:
                        failures.append(
                            "%s/%s guarded case compared in shadow"
                            % (op, name))
                if mode == "on":
                    after = rust_bridge.on_stats()
                    delta = after["served"] - before_on["served"]
                    served += delta
                    if expect_rust and delta < 1:
                        failures.append(
                            "%s/%s on served delta=%d"
                            % (op, name, delta))
                    if not expect_rust and delta != 0:
                        failures.append(
                            "%s/%s guarded case served in on"
                            % (op, name))
            if not (results["off"] == results["shadow"]
                    == results["on"]):
                failures.append("%s/%s three-state mismatch: %r"
                                % (op, name, results))
        # 未接线 op：on 态也绝不执行 Rust（每模块抽样）
        os.environ["MBOT_RUST_EXEC"] = "on"
        for module, op in (("batch21", "caller_may_manage"),
                           ("batch22", "image_field"),
                           ("batch24", "billing_allowed"),
                           ("batch27", "backup_quota"),
                           ("batch30", "dns_records"),
                           ("batch31", "upload_validate"),
                           ("batch32", "simplify_boot_volume"),
                           ("batch34", "launch_args"),
                           ("batch35", "diskless_plan"),
                           ("batch37", "attach_public_ips"),
                           ("batch38", "validate_cli_args")):
            before = rust_bridge.on_stats()["served"]
            got = rust_bridge.dispatch(
                module, op, {"x": 1}, lambda: "py",
                lambda r: "rust")
            if got != "py" or rust_bridge.on_stats()["served"] != before:
                failures.append("unwired %s/%s ran Rust" % (module, op))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        os.environ.pop("MBOT_RUST_EXEC", None)
        os.environ.pop("MBOT_RUST_EXEC_MODULES", None)

    stats = rust_bridge.shadow_stats()
    for key in ("mismatch", "invalid_result", "extract_failed",
                "run_failed"):
        if stats[key]:
            failures.append("shadow %s=%d" % (key, stats[key]))
    if rust_bridge.on_stats()["fallback"]:
        failures.append("on fallback=%d"
                        % rust_bridge.on_stats()["fallback"])
    ops = sorted({op for op, _n, _f, _e in CASES})
    print("ops covered: %d (%s)" % (len(ops), ", ".join(ops)))
    print("cases: %d, shadow compared: %d, on served: %d"
          % (len(CASES), compared, served))
    print("shadow stats: %s" % stats)
    print("on stats: %s" % rust_bridge.on_stats())
    if failures:
        print("FAILURES (%d):" % len(failures))
        for failure in failures:
            print(" -", failure)
        return 1
    print("oci shadow differential: ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
