# Batch104 SPEC — handlers_client 后段 (VERSION 3.52, zh)

Source: public handlers_client memory balloon/clear pure logic, as
circled by 老大 2026-12-25 (VERSION 3.52, zh). Python spec
(`batch104_pure_spec.py`) is the sole specification; Rust mirrors it.
Shadow pool only: not deployed, not hooked into execution, not pushed.
handlers_client is fully covered after this batch.

## Envelope
`{"schema_version":1,"op":...,"input":{...}}` on stdin (1MiB cap) ->
`{"ok":true,"result":{...}}`; errors `bad_json` / `bad_schema_version` /
`unknown_op` / `bad_input` / `internal`, nonzero exit; Python falls back
to the original implementation on any failure.

## Ops (21)
- `build_memhog_command(fraction)`: nohup python3 reads MemTotal from
  /proc/meminfo, size=int(total*fraction) (default 0.25), bytearray,
  touches every 4096 bytes, sleep 1000000000, log /tmp/mbot_memhog.log,
  echo $!.
- `parse_hog_pid(output)`: whole stripped ASCII digits, else reversed
  lines stripped digits, else null.
- `build_kill_command(pid)`: int pid -> kill ... && echo KILLED ||
  echo GONE; invalid pid -> empty command + error.
- `parse_kill_output(output)`: killed = "KILLED" in output.
- `build_drop_caches(sudo)`: sync; sudo sh -c 'echo 3 > ...' / plain
  echo 3 > /proc/sys/vm/drop_caches.
- `load_hogs(data,error)`: error -> {}; dict data as-is, else {}.
- `save_hogs(records)`: atomic_write marker, records dict or {}.
- `record_hog(records,id,pid,host,now)`: pid int, started = now (iso
  string as-is, numeric stringified), host; save marker; invalid id/pid
  -> unchanged, saved=false.
- `remove_hog(records,id)`: missing -> removed=false; else delete +
  save marker, removed=true.
- `resolve_mem_target(public_ip,hosts,defaults)`: empty ip -> error
  实例没有公网 IP; hosts null -> load_hosts marker; host entry matching
  ip with key_path/key_present -> its port (or 22) / username (or root),
  source=hosts; else defaults port/user/key presence, source=defaults.
  Key path itself is never echoed, presence only.
- `start_hog(result,timeout)`: default timeout 30; nonzero exit ->
  error (stdout+stderr).strip()[:200]; pid unparsable -> error
  stdout.strip()[:200]; else pid.
- `clear_hog(pid,sudo,kill_result,drop_result,timeout)`: no pid ->
  killed=null and no kill call; else kill parse KILLED; drop code==0 ->
  drop_ok, output strip[:300]; both commands returned.
- `mem_pick_keyboard(instances,prefix,hogs)`: name or id[-4:], 🧠 when
  id in hogs, callback prefix:pick:idx, cancel row.
- `mem_confirm_keyboard(prefix,idx,text)`: prefix:go:idx + cancel.
- `load_running_instances(instances,error)`: error -> running=null +
  fmt error text; else state exactly RUNNING.
- `handle_memballoon(running,error,hogs)`: error / empty (没有运行中的
  实例) / store instances, lines idx name shape (VM.Standard. stripped)
  已占用 marker, 25% note, mh pick keyboard. Menu 23.
- `memballoon_callback(data,inst,record)`: action/idx parse; inst null
  -> expired, reopen menu 23; pick with record -> ⚠️ pid/started, clear
  in menu 24 first; pick without -> confirm 25% mh keyboard; go ->
  memballoon_go marker; else parameter error.
- `memballoon_go(inst,name,hogs,target,error,pid,error_stage)`:
  duplicate in hogs -> ⚠️ pid, menu 24; resolve error -> ❌; remote
  error -> ❌ 远程执行失败; no pid -> ❌ 未返回 PID; else record marker,
  ✅ pid 25%, menu 24 note, progress ⏳ text.
- `handle_memclear(running,error,hogs)`: like balloon, menu 24, mc
  prefix, 有占用 marker, kill+drop explanation.
- `memclear_callback(data,inst,record)`: inst null -> menu 24 expired;
  pick with record -> pid/started will be killed + drop caches; without
  -> cache only; mc confirm keyboard; go marker.
- `memclear_go(inst,name,record,target,error,result,removed,
  error_stage)`: pid from record; resolve error -> ❌; sudo when
  username != root; remote error -> ❌; lines pid null/killed/gone,
  drop ok/failed (output or 未知错误), record removed/not; remove
  marker when record present.

## Reconstruction ambiguities (for 老大 to verify)
- Input field names and return shape (flat dict with ok, keyboard
  [[{text,callback_data}]], calls/store markers, progress_text).
- error_stage enum remote/other; resolve error via target.error or
  error with non-remote stage; unknown stages fall through.
- Memhog command wording reconstructed (python3 -c, MemTotal KiB*1024,
  touch stride 4096); fraction canonicalised to 10-decimal trim,
  non-finite/invalid -> 0.25, numeric strings accepted.
- Instance aliases display_name|name, state|lifecycle_state|
  lifecycle-state, public_ip|public-ip; shape strips VM.Standard. only.
- load_hogs returns dict data as-is (no hogs-key unwrap); record id
  numeric stringified; started numeric now stringified, not iso-converted.
- resolve: hosts null simulates load returning empty; key presence via
  key_path non-empty or key_present; defaults username|user.
- start/clear result aliases exit_status|code, output|stdout+stderr;
  clear drop output from stdout+stderr; timeout 0/invalid -> 30.
- Callback idx echoed as parsed (negative accepted, inst resolved by
  caller); go returns dispatch marker only, execution in *_go ops.
- strip/lines/digit approximations: ASCII digits only for pid,
  splitlines vs Rust lines, strip unicode whitespace, [:200]/[:300]
  count Unicode code points.
