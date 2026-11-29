# Security Policy / 安全政策

## Supported Versions / 支持的版本

| Version | Supported |
| ------- | --------- |
| v2.26.x（当前发布线） | ✅ |
| < v2.26.0 | ❌（请升级到最新发布） |

只有最新发布线会收到安全修复。安装与升级只签出已发布的 tag
（`install.sh` 的 `MBOT_PINNED_TAG`），不跟 `main` 分支的最新提交。

## Reporting a Vulnerability / 报告漏洞

请不要在公开 Issue 里贴可利用细节。优先通过以下任一方式私下报告：

- GitHub 私密漏洞报告（Security → Report a vulnerability），或
- 发邮件给仓库维护者（见 GitHub 仓库主页的联系方式），标题注明 `[M_Bot 安全漏洞]`。

报告请尽量包含：受影响版本、复现步骤（不要含真实凭据/Token/OCID）、
影响范围（是否需登录、是否需管理员权限）。我们会在确认后尽快修复，
并在发布说明里致谢（经报告者同意）。

## Response & Fix Timelines / 响应与修复期限

- **确认回执**：收到私下报告后 **48 小时内**回复确认（是否复现、严重程度）。
- **严重（Critical）**：可远程利用、无需登录即可读写数据或执行命令，
  或凭据/Token 泄露——确认后 **7 天内**修复并发布补丁版本。
- **高危（High）**：需登录或特定条件才能利用，造成越权或数据泄露——
  确认后 **30 天内**修复并发布。
- **中危（Medium）**：影响有限、需多重条件——**90 天内**修复，随下个
  常规版本或补丁版本发布。
- **低危（Low）**：加固类问题——记入待办，随常规版本修复。
- 修复完成前不公开细节；若报告者需要，可在修复后 90 天再公开披露。

## Security Releases / 安全版本发布机制

- 安全修复只发**补丁版本**（修订号 +1，如 v2.26.3 → v2.26.4），不混
  新功能；`VERSION`、`CHANGELOG.md` 与 `CHANGELOG.en.md` 同步更新，
  CHANGELOG 里单列 Security 节，写明影响范围与修复内容（不写可利用细节）。
- 发布只打已验证的 tag（`install.sh` 的 `MBOT_PINNED_TAG`），安装与
  自动升级只签出该 tag 并校验 HEAD 与 tag 的 commit 一致；tag 的 GPG
  签名校验是后续工作（tag 尚未签名，见上）。
- 依赖安全更新（Dependabot 安全 PR）优先于功能 PR 合入：合入前先在
  测试机上跑通相关测试，再改 `requirements.txt` 的 pin 并重新生成
  `requirements.lock`，同步改 VERSION/CHANGELOG。

## Dependency Scanning / 依赖安全检查（Dependabot + pip-audit）

- **Dependabot**：已配 `.github/dependabot.yml`，每周一 03:00
  （Asia/Singapore）检查 `requirements.txt`（pip）与 GitHub Actions
  的新版，安全更新提 PR（上限 10 个）；PR 只是提议，合入前按上节
  流程在测试机上验证。
- **pip-audit**：每周手动（或 CI 定时）跑一次：
  `pip install pip-audit && pip-audit -r requirements.txt`，
  有漏洞的包先升到已修复版、改 pin、重新生成 `requirements.lock`，
  再按上节发补丁版本；`pip-audit` 的结果不直接进仓库，只作为
  发布前的检查项记录在版本更新说明里。
- **lockfile**：`requirements.lock` 由 pip-compile 生成
  （`pip-compile --generate-hashes --allow-unsafe
  --output-file=requirements.lock requirements.txt`），含全部传递
  依赖的 hash；安装时用 `pip install --require-hashes
  -r requirements.lock` 校验。

## Supply Chain / 供应链说明

- **代码**：安装/升级只签出已发布 tag（`MBOT_PINNED_TAG`，默认当前
  版本），校验 HEAD 与 tag 的 commit 一致，失败中止；tag 的 GPG 签名
  校验是后续工作（tag 尚未签名）。
- **Python 依赖**：`requirements.txt` 对直接依赖 `==` 精确 pin，
  每次升级前先在测试机上跑通相关测试；Dependabot 每周检查新版。
- **lego**：`install.sh` 下载 lego v5.7.0 后先验官方 SHA256 再解压，
  不符中止并回落自签证书。
- **nginx**：`install.sh` 与 `scripts/nginx-auto-update.sh` 下载
  `nginx_signing.key` 后核对官方指纹，不符中止。
- **Xray**：`scripts/xray-auto-update.sh` 只装固定版本
  （`XRAY_VERSION`），下载后验 SHA256，失败回滚并告警。
- **DD 重装**：`oci/dd_init.py` 下载 InstallNET.sh 后验 SHA256 再执行，
  不符拒绝；DD 的 SSH 用 `RejectPolicy` + host key 指纹钉住。

## Credentials / 凭据

- 绝不要把真实 Token、密码、API Key、OCID、IP、邮箱贴进 Issue、
  PR、日志或聊天记录；凭据只走安全入口或本机配置文件
  （`M_bot_config.conf`、`.mbot.env`，均为 600 权限）。
- 面板与机器人绝不把 root 密码发给浏览器、不记进日志。
