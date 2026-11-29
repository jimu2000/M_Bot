# tests/fixtures

测试夹具（假数据），绝不写进生产文件。

- `presets_test_data.json`：从 `tgbot/presets.json` 里移出来的 71 条
  重复测试预设（2026-11-24 起测试运行反复追加造成的重复条目；
  生产文件只留去重后的 4 条真实形态预设）。内容只有占位 OCID
  （`ocid1.image.oc1..xxxxxxxx` / `aaa111` 等），无真实凭据。
  机器人/面板代码读预设只认 `tgbot/presets.json`，不要把本文件
  指给生产配置，也不要把它同步到部署机。
