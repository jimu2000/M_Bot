# batch43 SPEC — web/captcha 纯逻辑（VERSION 3.42）

规格来源：老大互联规格一条（2026-12-25），合成答案/IP，随机数与时间作输入。
影子池：未部署、未接执行、未推 GitHub。文件只走中枢附件。

## 信封
stdin JSON `{schema_version:1, op, input}` → stdout `{ok:true,result}`；
错误 `{ok:false,error:{code}}`，code ∈ bad_json/bad_schema_version/
unknown_op/bad_input/internal，失败非零退出，Python 侧失败回退原实现。

## op（8）
- answer_from_indices(indices, length)：字符集
  `23456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz`（55 字）；
  length None 用 indices 长度。
- captcha_svg(answer, randoms)：randoms 整数序列依次供 3 条线
  x1 y1 x2 y2、每字符颜色 r g b 与 y；svg 160x60 viewBox 0 0 160 60，
  rect 白底，line stroke #cccccc width1，text x 起 14 步长
  (160-28)//max(1,len)，font monospace size32 bold，fill #rrggbb
  两位小写，字符原样不转义。返回 {text, mime:image/svg+xml}。
- create_decision(records, now, expire_seconds, max_stored, new_id, answer)：
  先删 expires≤now；剩余 count≥max 假「验证码存储已满（count 条），
  请稍后再试」；成功加 new_id→{answer, expires:now+expire}，
  返回 [true,new_id,answer,records] / [false,error,records]。
  expire/max None 用 300/1000。
- verify_decision(records, captcha_id, answer, now)：id 或 answer 假
  返回 [false, records 不删]；查 row 后无论结果删该 id；row 无、
  expires≤now、expected 非字符串均假；expected lower 与 str(answer)
  lower 恒定时间比较。返回 [result, 剩余 records]。
- rate_decision(records, key, now, limit, window)：key 或空；
  先删 window_start≤now-window；row 无或 now-window_start≥window 时
  设 {window_start:now,count:1} 返回 [true,0,records]；
  count≥limit 返回 [false, int(window-(now-window_start)) 向零截断,
  records]；否则 count+1 返回 [true,0,records]。
  limit/window None 用 20/60。cleanup 条件 ≤ 与 row 过期 ≥ 边界差照抄。
- cleanup_captchas(records, now)：删 expires≤now，返回 [剩余, 删除数]。
- cleanup_rate(records, now, window)：删 window_start≤now-window，
  返回 [剩余, 删除数]，window None 用 60。
- captcha_constants()：chars、length5、expire300、rate_limit20、
  window60、max_stored1000、width160、height60。

## 重建歧义（待老大核原文）
- 输入字段名假设：indices/length/answer/randoms/records/now/
  expire_seconds/max_stored/new_id/captcha_id/key/limit/window；
  records 形态假设 captcha 为 id→{answer,expires}、rate 为
  key→{window_start,count}；constants/svg 返回键名假设。
- answer_from_indices：index 按 %55 取字符（负数 Python 取模）；
  indices 短于 length 时循环复用补齐，长于截断；空 indices 返回空串；
  非整数 index int 化近似（bool→1、浮点截断、其余 0）。
- captcha_svg：结构串按规格拼装假设（属性序/rect fill #ffffff/
  font-family 等）；颜色分量 %256 两位小写；坐标原样 str() 近似；
  randoms 不足补 0、多余忽略；answer 非字符串 str() 近似。
- create：new_id 作 dict 键 str() 近似（None→"None"）但返回值原样；
  now/expire 非数字按 0，整数和保持整数、浮点和保持浮点；
  max 非数字不判满；records 非 dict 按空；row 缺 expires 或非数字
  不被 cleanup 删除。
- verify：row 缺 expires 或非数字按过期假（fail-closed）；
  now 非数字不判过期；删除只删目标 id，不顺带 cleanup 其他过期项。
- rate：row 缺 window_start 或非数字按新窗口重置；count 缺失/非数字
  按 0 再 +1；key 非字符串真值 str() 近似；limit/window 非数字时
  不判限/retry 按 0 近似。
- cleanup：row 非 dict 或时间字段非数字保留不删。
