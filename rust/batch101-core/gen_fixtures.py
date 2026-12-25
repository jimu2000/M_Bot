#!/usr/bin/env python3
import copy, json, pathlib
import batch101_pure_spec as spec
HERE = pathlib.Path(__file__).parent
KEY1 = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAISyntheticKeyMaterial0001 alice@example"
KEY2 = "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQSyntheticKeyMaterial0002 bob"
KEYS = [{"key": KEY1, "added_at": "2026-12-25T00:00:00Z"},
        {"key": KEY2, "added_at": "2026-12-25T01:00:00Z"}]
OCI = ("[DEFAULT]\nuser=ocid1.user.oc1..synthetic\n"
       "fingerprint=aa:bb:cc\ntenancy=ocid1.tenancy.oc1..synthetic\n"
       "region=ap-singapore-1\nkey_file=~/.oci/key.pem\n")
BASE = {
 "validate_pubkey": {"text": KEY1},
 "load_ssh_keys": {"data": KEYS},
 "save_ssh_keys": {"keys": KEYS},
 "add_ssh_key": {"keys": KEYS[:1], "text": KEY2,
                 "now": "2026-12-25T02:00:00Z"},
 "remove_ssh_key": {"keys": KEYS, "idx": 0},
 "fmt_key_line": {"entry": KEYS[0], "idx": 0},
 "fmt_key_list": {"keys": KEYS},
 "pubkey_keyboard": {"keys": KEYS},
 "pubkey_command": {"keys": KEYS},
 "pubkey_callback": {"data": "pk:add", "keys": KEYS},
 "handle_pubkey_text": {"text": KEY1, "valid": True, "added": True},
 "validate_proxy": {"url": "socks5://127.0.0.1:1080"},
 "load_proxy": {"data": {"proxy_url": "http://127.0.0.1:7890"}},
 "save_proxy": {"url": "http://127.0.0.1:7890", "parent": True},
 "proxy_keyboard": {"current": "http://127.0.0.1:7890"},
 "oproxy_command": {"current": None},
 "oproxy_callback": {"data": "px:set", "current": None},
 "handle_proxy_text": {"text": "https://127.0.0.1:8443"},
 "extract_oci_block": {"text": "noise\noci=begin\n" + OCI + "oci=end\ntail"},
 "parse_oci_config": {"text": OCI},
 "read_oci_sections": {"path_exists": True,
                       "sections": {"DEFAULT": {"user": " u1 ",
                                                "tenancy": "t1"}}},
 "existing_oci_identities": {"sections_by_path": {
     "~/.oci/config": {"DEFAULT": {"user": "u1", "tenancy": "t1"}},
     "/root/.oci/config": {"OTHER": {"user": "u2", "tenancy": "t2"},
                           "EMPTY": {"user": "", "tenancy": "t3"}}}},
}
VARIANTS = [
 {}, {"text": ""}, {"text": "   "},
 {"text": "-----BEGIN OPENSSH PRIVATE KEY-----"},
 {"text": "ssh-ed25519"}, {"text": "ssh-dss AAAAB3 synthetic"},
 {"text": "ecdsa-sha2-nistp256 AAAAE2 synthetic comment here"},
 {"text": "sk-ssh-ed25519@openssh.com AAAA synthetic"},
 {"delegate_error": "base64 解码失败"}, {"delegate_error": "已带句号。"},
 {"error_stage": "delegate"}, {"error_stage": "delegate",
  "error_text": "wire 格式错误"},
 {"data": []}, {"data": {"keys": KEYS}}, {"data": {}}, {"data": None},
 {"data": "nope"}, {"error": True},
 {"keys": []}, {"keys": KEYS[:1]}, {"keys": [KEY1, "ssh-rsa AAAA"]},
 {"keys": [{"key": "ssh-ed25519 AAAA"}]}, {"keys": None},
 {"text": KEY1}, {"text": "  " + KEY1.replace(" ", "  ") + " "},
 {"now": 1766620800}, {"now_iso": "2026-01-01T00:00:00Z"},
 {"idx": 1}, {"idx": -1}, {"idx": 5}, {"idx": "0"}, {"idx": "x"},
 {"idx": None}, {"idx": True}, {"entry": KEY2}, {"entry": {}},
 {"entry": {"key": "ssh-rsa SHORT"}}, {"entry": None},
 {"data": "pk:del:0"}, {"data": "pk:del:-1"}, {"data": "pk:del:9"},
 {"data": "pk:confirmdel:0"}, {"data": "pk:confirmdel:-1"},
 {"data": "pk:confirmdel:0", "removed": None},
 {"data": "pk:what"}, {"data": ""},
 {"valid": False, "error": "不支持的公钥类型：ssh-dss。"},
 {"valid": False}, {"added": False},
 {"url": ""}, {"url": "http://127.0.0.1:7890"},
 {"url": "HTTPS://proxy.example:8443"}, {"url": "socks5://"},
 {"url": "ftp://proxy.example"}, {"url": "http://a b"},
 {"url": None}, {"parent": False}, {"parent": None},
 {"current": "socks5://127.0.0.1:1080"}, {"current": ""},
 {"data": "px:clear", "current": "http://127.0.0.1:7890"},
 {"data": "px:clear", "current": None},
 {"data": "px:confirmclear", "current": "http://127.0.0.1:7890"},
 {"data": "px:what"},
 {"text": "ftp://proxy.example"}, {"text": " socks5://127.0.0.1:1080 "},
 {"text": OCI}, {"text": ""}, {"text": "\ufeff" + OCI},
 {"text": "oci=begin\n" + OCI},
 {"text": "oci=begin\nold\noci=begin\n" + OCI + "oci=end"},
 {"text": "[DEFAULT]\nuser=u\n"},
 {"text": "user=u\n"},
 {"text": "[cloudflare]\ncf_token=synthetic-token\n"},
 {"text": "[cloudflare]\ncf_key=synthetic-key\ncf_email=a@example.com\n"},
 {"text": "[cloudflare]\ncf_account_key=synthetic-key\ncf_email=a@example.com\n"},
 {"text": "[cloudflare]\ncf_key=synthetic-key\n"},
 {"text": OCI + "\n[SECOND]\nuser=u2\n"},
 {"text": "[bad name!]\nuser=u\n"},
 {"text": OCI.replace("key.pem", "key.txt")},
 {"text": OCI.replace("key.pem", "KEY.PEM")},
 {"text": OCI + "unknown_key=x\n"},
 {"text": OCI + "pass_phrase=synthetic-pass\n"},
 {"text": OCI + "compartment=ocid1.compartment.oc1..synthetic\n"},
 {"text": "[azure]\nuser=u\n"},
 {"text": OCI.replace("region=ap-singapore-1", "region: ap-singapore-1")},
 {"text": OCI.replace("user=ocid1.user.oc1..synthetic",
                      "user = ocid1.user.oc1..synthetic ")},
 {"text": "; comment\n# comment\n" + OCI},
 {"text": "[DEFAULT]\nuser=u\n  continued\nfingerprint=f\ntenancy=t\nregion=r\nkey_file=k.pem\n"},
 {"text": "not ini at all"},
 {"text": "[]\nuser=u\n"},
 {"path_exists": False}, {"error": True},
 {"sections": {}}, {"sections": None},
 {"sections": {"A": {"user": " u ", "tenancy": " t "}, "B": "nope"}},
 {"sections_by_path": []}, {"sections_by_path": None},
 {"sections_by_path": [{"path": "a", "sections": {"DEFAULT": {"user": "u1", "tenancy": "t1"}}}]},
 {"sections_by_path": {"a": {"DEFAULT": {"user": "u1", "tenancy": "t1"}},
                       "b": {"DEFAULT": {"user": "u1", "tenancy": "t1"}}}},
]
cases = []
for op, base in BASE.items():
    for i, var in enumerate(VARIANTS):
        inp = copy.deepcopy(base)
        inp.update(copy.deepcopy(var))
        cases.append({"name": f"{op}-{i}", "op": op, "input": inp,
                      "expected": spec.run(op, copy.deepcopy(inp))})
(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
