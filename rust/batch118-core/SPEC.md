# Batch118 SPEC — clouds 小模块纯逻辑（VERSION 3.56，zh）

来源：老大圈定规格（2026-12-25 21:38 CST），公开版 VERSION 3.56。合成云账号/实例，
凭据只传存在性。未部署、未接执行、未推 GitHub，影子池攒批。clouds 小模块至此全覆盖。

## 统一标准
- `schema_version=1` 信封，op 分工，错误码 `bad_json`/`bad_schema_version`/`unknown_op`/
  `bad_input`/`internal`，失败非零退出，失败回退 Python；stdin 1MiB 上限。
- 纯逻辑：无网络/文件/环境/系统时间/unsafe；副作用只以 calls/logs 标记表示。
- 唯一依赖 serde_json 1.0.157（preserve_order，crates.io，MIT OR Apache-2.0）+ std。
- 凭据只传存在性；kwargs/config 里出现形似密钥的原始值一律转 `*_present` 不回显。

## 9 op
clouds_init_exports / cloud_base_provider / aws_provider / azure_provider /
do_provider / gcp_provider / solusvm_provider / virtfusion_provider /
cloud_provider_method

## 规则要点
- init exports 顺序：CloudProvider、AWS、GCP、Azure、DO、SolusVM、VirtFusion，
  `__all__` 同序，附 class→module 映射与 providers 表。
- base：ABC，name/display_name 均为 None，config dict 深拷贝（脱敏），不可实例化
  （TypeError 文案列 11 个抽象方法）；11 方法 list/get/create/start/stop/restart/
  terminate/list_ips/change_ip/list_volumes/quota（规范名 list_instances 等），
  附返回形状字段表。
- aws（aws/AWS）：access_key_id/secret_access_key 存在性，arg→kwargs→
  AWS_ACCESS_KEY_ID/AWS_SECRET_ACCESS_KEY env fallback；region arg→kwargs→
  AWS_REGION→AWS_DEFAULT_REGION→默认 us-east-1。
- azure（azure/Azure）：subscription/tenant/client/secret 存在性，
  AZURE_SUBSCRIPTION_ID/AZURE_TENANT_ID/AZURE_CLIENT_ID/AZURE_CLIENT_SECRET fallback。
- do（do/DigitalOcean）：token_present 或 DIGITALOCEAN_TOKEN。
- gcp（gcp/GCP）：credentials 存在性（GOOGLE_APPLICATION_CREDENTIALS fallback），
  project/zone 直传值（arg→kwargs，无 env）。
- solusvm（solusvm/SolusVM）：api_url/api_key/api_hash 存在性，
  SOLUSVM_URL|SOLUSVM_API_URL、SOLUSVM_KEY|SOLUSVM_API_KEY、
  SOLUSVM_HASH|SOLUSVM_API_HASH fallback。
- virtfusion（vf/VirtFusion）：kwargs 拷贝后 setdefault api_url/api_token——
  kwargs 已有键（哪怕空）优先于 api_url_present 参数与 env；
  env VIRTFUSION_API_URL|VIRTFUSION_URL、VIRTFUSION_API_TOKEN|VIRTFUSION_TOKEN。
- 每 provider 输出 config（存在性/值/extras 脱敏）、fields（present/value+source+env）、
  required/missing/configured、11 方法 NotImplemented 文案表。
- cloud_provider_method：provider 别名（key/name/display/class，大小写不敏感，
  digitalocean/virtfusion/base）+ 方法规范名/短名；未知 provider/方法回
  ValueError 文案；base 回 TypeError 抽象文案；其余回 NotImplementedError 文案
  + 返回形状 + configured/missing。

## 重建歧义（待老大核）
- 输入字段名与返回形态（helper 扁平 dict 带 ok、calls/logs 标记、fields/config 形态）；
  args_present 接受 dict 或名字列表，env 值只判真值不回显（region 除外）。
- class 名假设 AWSProvider/GCPProvider/AzureProvider/DigitalOceanProvider/
  SolusVMProvider/VirtFusionProvider；module 假设 clouds.base/aws/gcp/azure/do/
  solusvm/virtfusion。
- 方法规范名假设 list_instances/get_instance/create_instance/start_instance/
  stop_instance/restart_instance/terminate_instance/list_ips/change_ip/
  list_volumes/get_quota，短名 list/get/create/start/stop/restart/terminate/quota。
- NotImplemented 文案假设「{display} provider 尚未实现：{method}」；
  未知 provider/方法文案假设「未知云服务商：/未知方法：」。
- env 名与 fallback 顺序、AWS region 默认 us-east-1、GCP project/zone 无 env 无默认、
  required 集合（aws 双 key、azure 四件、do token、gcp credentials+project、
  solusvm 三件、vf url+token）均为重建假设。
- 返回形状字段（instance/volume/quota）为重建假设；start/stop/restart/terminate/
  change_ip 假设 bool，list_ips 假设 list[str]。
- 脱敏：键名含 secret/token/password/passwd/api_key/apikey/api_hash/credential/
  private_key/access_key 且非 *_present 的原始值转存在性，递归处理嵌套 dict/list。
- strip/lower 近似（Unicode trim/lowercase），长度按 Unicode 码点计。
