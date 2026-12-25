#!/usr/bin/env python3
import copy, json, pathlib
import batch108_pure_spec as spec
HERE = pathlib.Path(__file__).parent
BASE = {
 "bot_constants": {},
 "setup_logging": {"log_file": "/tmp/mbot.log", "level": "INFO"},
 "post_init": {"commands": [{"command": "start"}, {"command": "help"}]},
 "build_application": {"token_present": True, "allowed": [42, 7],
                       "job_queue": True},
 "check_proxy": {"result": "http://127.0.0.1:7890"},
 "bot_main": {"allowed": [42, 7]},
 "client_ops_constants": {},
 "subprocess_env": {"env": {"PATH": "/usr/bin", "HOME": "/root",
                            "SECRET_X": "nope", "LANG": ""},
                    "home": "/root"},
 "run_command_spec": {"cmd": ["systemctl", "is-active", "mbot-web"],
                      "timeout": 60,
                      "result": {"returncode": 0, "stdout": "active\n",
                                 "stderr": ""}},
 "pip_install": {"args": ["--require-hashes", "-r", "requirements.lock"],
                 "label": "安装依赖",
                 "result": {"returncode": 0, "stdout": "ok", "stderr": ""}},
 "service_status": {"service": "web",
                    "result": {"returncode": 0, "stdout": "active\n"}},
 "restart_service": {"service": "bot",
                     "result": {"returncode": 0, "stdout": "", "stderr": ""}},
 "is_git_repo": {"path": "/opt/rbot-clone",
                 "result": {"returncode": 0, "stdout": "true\n"}},
 "git_rev_parse": {"path": "/opt/rbot-clone", "args": ["HEAD"],
                   "result": {"returncode": 0, "stdout": "abc123\n"}},
 "verify_pinned_release": {"path": "/opt/rbot-clone", "tag": "v3.7",
                           "commit": "abc123", "head": "abc123",
                           "tag_head": "abc123"},
 "upgrade_client": {"path": "/opt/rbot-clone", "tag": "v3.7",
                    "commit": "abc123",
                    "stage_results": {"fetch": {"tag_head": "abc123"},
                                      "checkout": {}},
                    "lock_content": "pip==26.3 --hash=sha256:x\n"},
 "ufw_allow_port": {"port": 9527, "host": "203.0.113.10",
                    "recorded_port": 16789, "user": "root",
                    "results": [{"returncode": 0, "stdout": "ok"}]},
}
VARIANTS = [
 {},
 {"error_stage": "guard", "error": "guard failed"},
 {"error_stage": "cleanup", "error": "cleanup failed"},
 {"error_stage": "audit", "error": "audit failed"},
 {"error_stage": "timeout", "error": "timed out"},
 {"error_stage": "os", "error": "io failed"},
 {"error_stage": "value", "error": "bad value"},
 {"error_stage": "runtime", "error": "runtime failed"},
 {"error_stage": "other", "error": "other failed"},
 {"error_stage": "file_not_found", "error": "missing"},
 {"error_stage": "warm", "error": "warm failed"},
 {"error_stage": "tag_verify", "error": "bad signature"},
 {"error_stage": "not_git"},
 {"allowed": []}, {"allowed": [1]}, {"allowed": ["9", 3, 3]},
 {"job_queue": False}, {"job_queue": None}, {"token_present": False},
 {"level": "DEBUG"}, {"level": "bogus"}, {"level": ""},
 {"log_file": ""}, {"commands": []}, {"commands": ["start", "me"]},
 {"warm_error": True}, {"result": ""}, {"result": None},
 {"result": {"returncode": 1, "stdout": "out", "stderr": "boom"}},
 {"result": {"returncode": 3, "stdout": "failed\n", "stderr": ""}},
 {"result": {"returncode": 0, "stdout": "weird\n"}},
 {"result": {"code": 0, "stdout": "inactive"}},
 {"service": "web"}, {"service": "bot"}, {"service": "nope"},
 {"service": ""}, {"path": ""}, {"path": "/srv/app"},
 {"args": []}, {"args": ["--version"]}, {"label": ""},
 {"executable": "/opt/venv/bin/python"},
 {"env": {}}, {"env": {"HOME": "/home/x", "TZ": "Asia/Shanghai",
                       "USER": "root"}}, {"home": ""},
 {"cmd": []}, {"cmd": ["git", "status"]}, {"timeout": None},
 {"timeout": "30"},
 {"tag": ""}, {"tag": "v9.9"}, {"commit": ""}, {"commit": "zzz"},
 {"head": ""}, {"head": "def456"}, {"tag_head": ""},
 {"tag_verify": False}, {"tag_verify": {"returncode": 1}},
 {"is_git": False},
 {"stage_results": {"fetch": {"error_stage": "timeout"}}},
 {"stage_results": {"fetch": {"error_stage": "os",
                              "error": "git missing"}}},
 {"stage_results": {"fetch": {"returncode": 1, "stderr": "fetch boom"}}},
 {"stage_results": {"fetch": {"tag_head": ""}}},
 {"stage_results": {"fetch": {"tag_head": "other"}, "checkout": {}}},
 {"stage_results": {"fetch": {"tag_head": "abc123"},
                    "checkout": {"error_stage": "timeout"}}},
 {"stage_results": {"fetch": {"tag_head": "abc123"},
                    "checkout": {"returncode": 1, "stdout": "co boom"}}},
 {"lock_content": ""}, {"lock_content": None},
 {"lock_content": "pip==25.0 --hash=sha256:x\n"},
 {"lock_content": "# c\npip==26.3\t--hash=sha256:x\n"},
 {"port": 0}, {"port": 65536}, {"port": "9527"}, {"port": 22},
 {"host": ""}, {"host": "198.51.100.7"}, {"user": "ubuntu"},
 {"recorded_port": 22022}, {"recorded_port": None},
 {"recorded_port": 22, "default_port": 22},
 {"results": [{"returncode": 255}, {"returncode": 0}]},
 {"results": [{"error_stage": "timeout"}, {"error_stage": "timeout"},
              {"returncode": 0}]},
 {"results": [{"returncode": 1, "stderr": "ufw boom"}]},
 {"results": [{"error_stage": "os", "error": "ssh missing"}]},
 {"results": []},
]

def main():
    cases, seen = [], set()
    for op, base in BASE.items():
        inputs = []
        for v in VARIANTS:
            inp = copy.deepcopy(base); inp.update(copy.deepcopy(v))
            inputs.append(inp)
        for i, v in enumerate(VARIANTS):
            inp = copy.deepcopy(base)
            inp.update(copy.deepcopy(v))
            inp.update(copy.deepcopy(VARIANTS[(i + 17) % len(VARIANTS)]))
            inputs.append(inp)
        for inp in inputs:
            key = (op, json.dumps(inp, sort_keys=True, ensure_ascii=False,
                                  default=str))
            if key in seen:
                continue
            seen.add(key)
            cases.append({"name": f"{op}-{len(cases)}", "op": op,
                          "input": inp,
                          "expected": spec.OPS[op](copy.deepcopy(inp))})
    (HERE / "fixtures.json").write_text(
        json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
    print(len(cases))

if __name__ == "__main__":
    main()
