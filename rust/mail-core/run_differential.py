#!/usr/bin/env python3
"""Differential check: Rust binary vs Python spec (mail-src v3.38).

Expected values are computed live from the extracted Python pure
functions (inbox.py via stubbed tgbot deps; mailbox.py pure helpers
via AST extraction, avoiding FastAPI imports). All fixture data is
synthetic. Usage: run_differential.py [path-to-binary] [mail-src-dir]
"""
import ast
import json
import pathlib
import subprocess
import sys
import types

HERE = pathlib.Path(__file__).resolve().parent
BIN = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else (
    HERE / "rust/target/debug/mbot-mail-core")
SRC = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else HERE.parent / "mail-src"


def load_inbox():
    tgbot = types.ModuleType("tgbot")
    config = types.ModuleType("tgbot.config")
    config.DATA_DIR = "/nonexistent"
    secure = types.ModuleType("tgbot._secure_io")
    secure.atomic_write_json = lambda *a, **k: None
    secure.ensure_dir_mode = lambda *a, **k: None
    sys.modules.update({"tgbot": tgbot, "tgbot.config": config,
                        "tgbot._secure_io": secure})
    sys.path.insert(0, str(SRC))
    import inbox
    return inbox


def load_mailbox_pure():
    tree = ast.parse((SRC / "mailbox.py").read_text(encoding="utf-8"))
    keep = {"_parse_domains", "_coerce_id", "_clean_domain_param",
            "_clean_address_param", "_page_payload"}
    nodes = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in keep:
            node.decorator_list = []
            nodes.append(node)
        elif isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id in ("_DOMAIN_RE", "_ADDRESS_RE")
                for t in node.targets):
            nodes.append(node)
    mod = ast.Module(body=nodes, type_ignores=[])
    ns = {"re": __import__("re")}
    exec(compile(mod, "mailbox_pure", "exec"), ns)
    return ns


inbox = load_inbox()
mb = load_mailbox_pure()

OPS = {
    "clean_domains": lambda i: inbox._clean_domains(i.get("value")),
    "parse_domains": lambda i: mb["_parse_domains"](i.get("value")),
    "extract_code": lambda i: inbox.extract_code(
        i.get("text"), i.get("metadata")),
    "strip_html": lambda i: inbox._strip_html(i.get("text") or ""),
    "sanitize_mail_html": lambda i: inbox.sanitize_mail_html(i.get("html")),
    "decode_header": lambda i: inbox._decode_header(i.get("value")),
    "clamp_limit": lambda i: inbox._clamp_limit(
        i.get("limit"), i.get("default") or 20),
    "clamp_offset": lambda i: inbox._clamp_offset(i.get("offset")),
    "clean_domain_filter": lambda i: inbox._clean_domain_filter(
        i.get("domain")),
    "matches_domain": lambda i: inbox._matches_domain(
        i.get("address"), i.get("domain") or ""),
    "sanitize_address_row": lambda i: inbox._sanitize_address_row(
        i.get("row") or {}),
    "page_total": lambda i: inbox._page_total(i.get("data")),
    "coerce_id": lambda i: mb["_coerce_id"](i.get("raw")),
    "clean_domain_param": lambda i: mb["_clean_domain_param"](i.get("domain")),
    "clean_address_param": lambda i: mb["_clean_address_param"](
        i.get("address")),
    "page_payload": lambda i: mb["_page_payload"](
        i.get("page"), i.get("limit"), i.get("offset")),
    "normalize_mail": lambda i: inbox.normalize_mail(
        i.get("row"), full=bool(i.get("full"))),
}


def expected(op, inp):
    try:
        return {"ok": True, "result": OPS[op](inp)}
    except ValueError as e:
        return {"ok": False, "code": "bad_input", "message": str(e)}


def main():
    fixtures = json.loads((HERE / "fixtures.json").read_text(encoding="utf-8"))
    passed = failed = 0
    for fx in fixtures:
        exp = expected(fx["op"], fx["input"])
        req = {"schema_version": 1, "op": fx["op"], "input": fx["input"]}
        proc = subprocess.run([str(BIN)], input=json.dumps(req),
                              capture_output=True, text=True, timeout=10)
        try:
            got = json.loads(proc.stdout)
        except ValueError:
            got = {"ok": False, "raw": proc.stdout, "stderr": proc.stderr}
        if exp["ok"]:
            ok = (proc.returncode == 0 and got.get("ok") is True
                  and got.get("result") == exp["result"])
        else:
            ok = (proc.returncode != 0 and got.get("ok") is False
                  and got.get("error", {}).get("code") == exp["code"]
                  and got.get("error", {}).get("message") == exp["message"])
        if ok:
            passed += 1
        else:
            failed += 1
            print(f"FAIL {fx['name']} ({fx['op']})")
            print(f"  expected: {json.dumps(exp, ensure_ascii=False)}")
            print(f"  got(rc={proc.returncode}): "
                  f"{json.dumps(got, ensure_ascii=False)}")
    # Envelope error cases.
    for name, req, code in [
        ("bad-json", None, "bad_json"),
        ("bad-schema", {"schema_version": 2, "op": "clamp_offset",
                        "input": {}}, "bad_schema_version"),
        ("unknown-op", {"schema_version": 1, "op": "nope",
                        "input": {}}, "unknown_op"),
    ]:
        raw = "not json" if req is None else json.dumps(req)
        proc = subprocess.run([str(BIN)], input=raw, capture_output=True,
                              text=True, timeout=10)
        got = json.loads(proc.stdout)
        if proc.returncode != 0 and got["error"]["code"] == code:
            passed += 1
        else:
            failed += 1
            print(f"FAIL envelope {name}: {got} rc={proc.returncode}")
    print(f"differential: {passed} passed, {failed} failed "
          f"({len(fixtures)} fixtures + 3 envelope)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
