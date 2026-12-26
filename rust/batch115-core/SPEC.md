# Batch115 SPEC — tgbot/boot_form (VERSION 3.56)

Source: circled spec from leader (chat), VERSION 3.56, zh. Pure logic
only: no network/file/environment/system time; forms/images/presets
are inputs, time is an input, side effects are calls/logs markers.
Synthetic forms/images/presets only; fake public keys, password only
presence/length. Shadow pool only: not deployed, not hooked into
execution, not pushed to GitHub.

Envelope: `schema_version=1`, ops below, error codes
bad_json/bad_schema_version/unknown_op/bad_input/internal, failure
nonzero exit, stdin 1MiB cap, Python fallback on failure.

## Ops (32)

boot_form_constants, deploy_config, new_boot_form, user_boot_form,
amd_boot_form, parse_boot_int, toggle_boot_row, custom_boot_value,
boot_script_upload, boot_ssh_key_paste, shape_note, arch_for_shape,
image_region, resolve_boot_image, delay_summary, spec_for_form,
ad_region, region_mismatch, validate_boot_form,
display_name_for_shape, build_boot_preset, form_from_preset,
root_password_shape, normalize_boot_script, password_cloud_config,
build_boot_user_data, boot_labels, format_boot_form,
boot_option_label, custom_selected_label, boot_form_keyboard,
boot_preset_summary.

## Rules

- Constants: TZ+8, shapes arm A1/amd E2/intel E4, options
  cpu/os/ocpus/mem/disk/count/delay/key/root/pubip/sshport, row keys
  16 in order, single rows cpu/os, binary rows ipv6/dd/sec/dpl,
  ranges ocpus1-80 mem1-1024 disk50-200 count1-10 sshport1-65535
  delay0-3600, delay max 2, script max 65536 bytes, OL env names +
  placeholders, startup path /usr/local/bin/mbot-startup.sh, shape
  regex, default ssh port 16789, default disk 50.
- deploy_config: AD/subnet/image keys from plan (region+profile
  override) then env/image_ids then discovered fills missing;
  placeholders count as missing; missing list reported.
- new/user/amd forms: defaults delays [20], ipv6 false, dd true;
  dd_enabled false overrides dd off; amd = cpu amd + ubuntu + 1/1;
  user merges saved known keys over defaults.
- toggle: unknown row error; DD on disables os/script rows, DD
  disabled cannot enable; delay toggles in list, max 2; script none
  clears; key paste/generate keep public key, key none clears it;
  pubip yes/reserved/new/ephemeral/no, non-reserved clears
  reserved_ip_id; binary rows flip or set; single cpu/os re-select
  deselects to None; disk/sshport raw None -> default int.
- custom: shape regex (sets cpu custom), image id + 30-char prefix
  (sets os custom), delay single value, numeric ranges above.
- script upload: name default startup.sh, >65536 bytes rejected.
  ssh key paste: PRIVATE KEY rejected, validate error rejected.
- shape/arch/image_region: arm A1 aarch64, amd/intel x86_64, custom
  from shape; ocid region segment lowercased.
- resolve image: unselected os error; ubuntu by arch, same-region
  deploy image used, cross-region/placeholder goes to lookup marker
  (lookup result or old error); centos/oracle placeholder -> env
  error; custom image id passthrough.
- delay summary sorted; spec E2 = 1/1; ad_region strips -AD-n suffix
  lowercased; mismatch text includes profile.
- validate first-error order: cpu, os, image, non-E2 ocpus/mem, A1
  cap 4/24, disk, count, reserved, delay, none-key+none-root,
  cloud-config root, dd root, sshport, AD, subnet, use keys, paste
  key, region mismatch.
- display_name: E2 AMD_YYYY-MM-DD, A1 ARM_YYYY-MM-DD (Beijing
  UTC+8), other old format SHORT_OCPUSCmemG_YYYYMMDD.
- build_preset: validate then shape/image/spec/name/count/disk/
  delay/key/root/pubip/ipv6/script/dd/sec/dpl/sshport/target_cpu/
  note fields (password/public key presence only).
  form_from_preset inverse mapping with defaults.
- root_password_shape: uuid4 hex 32, value never in fixtures.
- normalize_script: shebang/cloud-config kept, else #!/bin/bash
  prepended; password_cloud chpasswd root placeholder;
  build_user_data cloud-config with write_files startup + runcmd,
  DD branch writes sshd port config and authorized_keys placeholder.
  Audit fix 2026-12-26: dd+script merge into a single top-level
  write_files list (sshd, authorized_keys, startup; runcmd after);
  ssh_port outside 1..=65535 falls back to default 16789.
- labels zh/en (labels.json single source, embedded into Rust);
  format form title + rows + hint, unselected shown; option label
  ✅ when selected, callback bf:row:value; keyboard rows in order
  plus oneclick/custom, upload/paste/generate, confirm/save;
  summary name/shape/spec/os/disk/count/delay/key/root/pubip/ipv6/
  script/sshport/dd/sec/dpl/target/note/quota lines.

## Ambiguities (reconstructed, leader to verify)

- Input field names and return shapes (flat dict with ok, calls
  markers, form/preset/deploy shapes).
- error_stage enum lookup/env/validate/other; unknown stage falls
  to the success path (explicitly matched stages excepted).
- Form field names (cpu/os/shape/image_id/ocpus/mem/disk/count/
  delays/key_mode/root_mode/pubip/ipv6/script/dd/sec/dpl/ssh_port/
  target_cpu/note) and option sets; sec/dpl assumed security
  hardening / deploy booleans; DD-disabled rows assumed os/script;
  delay unit seconds, range 0-3600; sshport options 22/16789.
- Deploy env key names (MBOT_AD/MBOT_SUBNET_ID/MBOT_IMAGE_*),
  plan keyed region->{profile} or "region|profile".
- Wording of errors/labels/keyboard/summary reconstructed;
  labels.json is the single label source for both sides.
- now accepts epoch seconds or ISO string (naive = UTC); Beijing
  date via UTC+8; old-format display name assumed
  SHORT_OCPUSCmemG_YYYYMMDD.
- user_data templates reconstructed with <root-password> /
  <public-key> placeholders; script content stored in form,
  preset keeps script name/presence only.
- strip/lower/format approximations; lengths in Unicode code
  points except script limit in UTF-8 bytes; numeric strings
  accepted in numeric positions.
