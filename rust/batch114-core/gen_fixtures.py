#!/usr/bin/env python3
import copy, json, pathlib
import batch114_pure_spec as spec
HERE = pathlib.Path(__file__).parent
MAPPING = {"1001": "en", "1002": "zh"}
BASE = {
 "i18n_constants": {},
 "i18n_strings_table": {},
 "normalize_lang": {"value": "zh-CN"},
 "lang_file_path": {"data_dir": "/srv/mbot/data"},
 "load_lang_map": {"data": {"1001": "en", "1002": "中文", "1003": "fr"}},
 "save_lang_map": {"mapping": MAPPING},
 "get_user_lang": {"user": 1001, "mapping": MAPPING},
 "set_user_lang": {"user": 1003, "lang": "english", "mapping": MAPPING},
 "toggle_user_lang": {"user": 1001, "mapping": MAPPING},
 "lang_of": {"context": {"user_data": {"lang": "en"}},
             "update": {"effective_user": {"id": 1002}}, "mapping": MAPPING},
 "set_context_lang": {"context": {"user_data": {}}, "lang": "en-US"},
 "translate_text": {"lang": "en", "key": "welcome",
                    "kwargs": {"name": "Vega"}},
 "translate_update": {"context": {}, "update": {"effective_user": {"id": 1001}},
                      "key": "help", "kwargs": {"count": 55},
                      "mapping": MAPPING},
 "menu_label": {"key": 1, "lang": "zh"},
}
VARIANTS = [
 {}, {"value": "en"}, {"value": " EN-GB "}, {"value": "zh-tw"},
 {"value": "zh-hans"}, {"value": "chinese"}, {"value": "中文"},
 {"value": "english"}, {"value": "fr"}, {"value": ""}, {"value": None},
 {"value": 42}, {"value": True}, {"lang": "en"}, {"lang": "xx"},
 {"lang": None}, {"data_dir": ""}, {"data_dir": "/srv/mbot/data/"},
 {"data_dir": "~/data", "home": "/home/fake"}, {"data_dir": "~", "home": "/home/fake"},
 {"data": {}}, {"data": []}, {"data": "nope"}, {"data": None},
 {"data": {"1": "EN", "2": None, "3": 42}},
 {"error_stage": "os"}, {"error_stage": "value"},
 {"error_stage": "attribute"}, {"error_stage": "other"},
 {"mapping": {}}, {"mapping": {"1001": "zh"}}, {"mapping": "nope"},
 {"user": None}, {"user": 1002}, {"user": 9999}, {"user": "1001"},
 {"user": {"id": 1001}}, {"user": {}},
 {"context": {}}, {"context": {"user_data": {"lang": "xx"}}},
 {"context": {"user_data": {"lang": "中文"}}, "update": {}},
 {"context": {"user_id": 1001}, "update": {}},
 {"update": {"user_id": 1002}}, {"update": {}},
 {"key": "help", "kwargs": {"count": 3}},
 {"key": "menu.13"}, {"key": "menu.55"}, {"key": "nope.key"},
 {"key": "changeip.confirm", "kwargs": {"name": "ARM_1"}},
 {"key": "welcome", "kwargs": {}},
 {"key": "welcome", "kwargs": {"other": 1}},
 {"strings": {"x.y": {"en": "Hello {name}"}} , "key": "x.y",
  "kwargs": {"name": "Vega"}},
 {"strings": {"x.y": {"zh": "你好"}}, "key": "x.y", "lang": "en"},
 {"strings": {"x.y": {"en": "only en"}}, "key": "x.y", "lang": "zh"},
 {"strings": {"x.y": {}}, "key": "x.y"},
 {"strings": {"fmt": {"zh": "{0:>6}|{name!r}|{{lit}}|{n:.2f}|{n:05d}"}},
  "key": "fmt", "kwargs": {"_args": ["ab"], "name": "x", "n": 3.14159}},
 {"strings": {"fmt": {"zh": "{missing}"}}, "key": "fmt",
  "kwargs": {"name": "x"}},
 {"strings": {"fmt": {"zh": "{5}"}}, "key": "fmt", "kwargs": {"_args": [1]}},
 {"strings": {"fmt": {"zh": "{name:zz}"}}, "key": "fmt",
  "kwargs": {"name": "x"}},
 {"strings": {"fmt": {"zh": "unclosed {name"}}, "key": "fmt",
  "kwargs": {"name": "x"}},
 {"strings": {"fmt": {"zh": "{x:20000000}"}}, "key": "fmt",
  "kwargs": {"x": "ab"}},
 {"strings": {"fmt": {"zh": "{x:.20000000f}"}}, "key": "fmt",
  "kwargs": {"x": 3.14159}},
 {"strings": {"fmt": {"zh": "{x:1001}|{x:.101f}"}}, "key": "fmt",
  "kwargs": {"x": 3.14159}},
 {"strings": {"fmt": {"zh": "{x:99999999999999999999}|"
                            "{x:.99999999999999999999f}"}}, "key": "fmt",
  "kwargs": {"x": 3.14159}},
 {"strings": {"fmt": {"zh": "{x:1000}"}}, "key": "fmt",
  "kwargs": {"x": "ab"}},
 {"strings": {"fmt": {"zh": "{x:.100f}"}}, "key": "fmt",
  "kwargs": {"x": 3.14159}},
 {"strings": {"fmt": {"zh": "{x:.000100f}|{x:>000010}"}}, "key": "fmt",
  "kwargs": {"x": 3.14159}},
 {"strings": {"fmt": {"zh": "{99999999999999999999}"}}, "key": "fmt",
  "kwargs": {"_args": [1]}},
 {"key": 13}, {"key": 55}, {"key": "1"}, {"key": 0},
]
cases = []
# full table: every key, both languages (534 x 2), placeholders filled
KW = {"name": "ARM_1", "count": 3, "error": "boom", "seconds": 30,
      "state": "RUNNING", "percent": 50, "result": "ok", "lang": "en",
      "used": 2, "cap": 4, "amount": "1.00", "limit": 100, "code": "123456",
      "time": "08:00", "_args": ["x"]}
for key in spec.STRINGS:
    for lang in ("zh", "en"):
        inp = {"lang": lang, "key": key, "kwargs": KW}
        cases.append({"name": f"table-{lang}-{key}", "op": "translate_text",
                      "input": inp,
                      "expected": spec.OPS["translate_text"](copy.deepcopy(inp))})
# menu labels both languages
for n in range(1, 56):
    for lang in ("zh", "en"):
        inp = {"key": n, "lang": lang}
        cases.append({"name": f"menu-{lang}-{n}", "op": "menu_label",
                      "input": inp,
                      "expected": spec.OPS["menu_label"](copy.deepcopy(inp))})
for op, base in BASE.items():
    variants = [{}] if op == "i18n_strings_table" else VARIANTS
    for i, var in enumerate(variants):
        inp = copy.deepcopy(base)
        inp.update(copy.deepcopy(var))
        cases.append({"name": f"{op}-{i}", "op": op, "input": inp,
                      "expected": spec.OPS[op](copy.deepcopy(inp))})
if __name__ == "__main__":
    (HERE / "fixtures.json").write_text(
        json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
    print(len(cases), "fixtures")
