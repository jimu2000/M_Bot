// File manager page: standalone SFTP browser reusing the backend in
// web/sftp.py and the SSH session APIs in web/ssh.py (the same APIs the
// terminal page's SFTP side panel uses). Sessions come from
// GET /api/ssh/sessions, or are created here via instance one-click
// connect (POST /api/ssh/connect-instance) or manual connect
// (POST /api/ssh/connect). Paths are always validated by the backend
// (confined to the home directory). Deletes use the in-page two-step
// confirm (MBot.confirmDialog), never window.confirm().
// 文件管理页：独立 SFTP 浏览器，复用 web/sftp.py 后端与 web/ssh.py 的
// SSH 会话接口（与终端页 SFTP 侧栏同一套）。会话来自
// GET /api/ssh/sessions，或在此新建（实例一键直连
// POST /api/ssh/connect-instance / 手动连接 POST /api/ssh/connect）。
// 路径一律由后端校验（限定在家目录内）。删除用页面内两步确认
// （MBot.confirmDialog），不用原生 confirm()。

'use strict';

var I18n = window.MBotI18n;
var MBot = window.MBot;  // app.js 暴露的工具对象。
function t(key, params) { return I18n ? I18n.t(key, params) : key; }
function $(id) { return document.getElementById(id); }
function showToast(text, type) {
  if (MBot && MBot.toast) MBot.toast(text, type || 'info');
  else if (window.console) console.log(text);
}

// ---------- 配置 ----------
const SFTP_MAX_EDIT = 1024 * 1024;  // Same as the backend MAX_EDIT_BYTES. 与后端 MAX_EDIT_BYTES 一致。
const CHUNKED_UPLOAD_THRESHOLD = 1024 * 1024;  // Files over 1 MB use chunked upload. 超过 1MB 的文件走分块上传。
const NEW_SESSION_VALUE = '__new__';  // “＋ 新建连接…”选项的值。
// For the frontend double-click check (a subset of the backend allowlist; the backend is the final check, so a miss only falls back to download). 前端双击判断用（后端白名单的子集；后端是最终校验，漏了也只是走下载）。
const SFTP_TEXT_EXTS = new Set([
  'txt', 'md', 'log', 'json', 'yaml', 'yml', 'toml', 'ini', 'cfg', 'conf',
  'sh', 'py', 'js', 'ts', 'css', 'html', 'xml', 'csv', 'sql',
  'c', 'h', 'cpp', 'go', 'rs', 'java', 'rb', 'php', 'pl', 'lua',
]);

function fmtSize(bytes) {
  if (bytes === undefined || bytes === null) return '--';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  return `${(bytes / 1024 / 1024 / 1024).toFixed(2)} GB`;
}

function fmtTime(mtime) {
  if (!mtime) return '--';
  const locale = (I18n && I18n.getLang && I18n.getLang() === 'en') ? 'en-US' : 'zh-CN';
  return new Date(mtime * 1000).toLocaleString(locale, { hour12: false });
}

function sftpJoin(dir, name) {
  if (!dir || dir === '/') return `/${name}`;
  return dir.endsWith('/') ? dir + name : `${dir}/${name}`;
}

function escapeHtml(s) {
  if (MBot && MBot.escapeHtml) return MBot.escapeHtml(s);
  return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

/** In-page text prompt (mkdir / rename share it): same modal-root pattern as app.js confirmDialog. 页面内文本输入框（新建目录 / 重命名共用）：与 app.js confirmDialog 同款弹框模式。 */
function promptText(title, label, initialValue) {
  return new Promise((resolve) => {
    const modal = $('sftp-prompt-modal');
    $('sftp-prompt-title').textContent = title;
    $('sftp-prompt-label').textContent = label;
    const input = $('sftp-prompt-input');
    const errEl = $('sftp-prompt-error');
    errEl.classList.add('hidden');
    input.value = initialValue || '';
    modal.classList.remove('hidden');
    input.focus();
    input.select();
    const done = (value) => {
      modal.classList.add('hidden');
      $('sftp-prompt-ok').onclick = null;
      input.onkeydown = null;
      resolve(value);
    };
    $('sftp-prompt-ok').onclick = () => done(input.value.trim());
    input.onkeydown = (e) => { if (e.key === 'Enter') done(input.value.trim()); };
    // The × / 取消 buttons carry data-close (bound once at page init to hide the modal); resolve null when they are used. × / 取消按钮带 data-close（页面初始化时统一绑了隐藏弹框），点它们时返回 null。
    modal.querySelectorAll('[data-close]').forEach((btn) => {
      btn.onclick = () => done(null);
    });
  });
}

class SFTPPage {
  constructor() {
    this.sessionId = null;
    this.sessions = [];
    this.hosts = [];
    this.instances = [];
    this.instanceProfile = null;
    this.instanceRegion = null;
    this.currentPath = null;
    this.home = null;
    this.entries = [];
    this.editingPath = null;
    this._bindUI();
    this.loadSessions();
  }

  /** 调后端接口：统一处理 {detail} / {ok:false, error} 两种错误信封；写请求带 CSRF。 */
  async _api(url, options = {}) {
    const method = (options.method || 'GET').toUpperCase();
    if (method !== 'GET' && method !== 'HEAD' && method !== 'OPTIONS') {
      const token = await MBot.csrfToken();
      if (token) options.headers = Object.assign({}, options.headers, { 'X-CSRF-Token': token });
    }
    const resp = await fetch(url, options);
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      const err = new Error(data.detail || data.error || t("sftp.request_failed", { status: resp.status }));
      err.data = data;
      err.status = resp.status;
      throw err;
    }
    return data;
  }

  // ---------- 会话选择 ----------

  _sessionLabel(s) {
    const label = `${s.username || 'root'}@${s.host || ''}:${s.port || 22}`;
    return s.active === false ? `${label}（${t("sftp.session_inactive")}）` : label;
  }

  async loadSessions(preselectId) {
    const select = $('sftp-session-select');
    try {
      const data = await this._api('/api/ssh/sessions');
      this.sessions = data.sessions || [];
    } catch (err) {
      this.sessions = [];
    }
    select.innerHTML = '';
    for (const s of this.sessions) {
      const opt = document.createElement('option');
      opt.value = s.session_id;
      opt.textContent = this._sessionLabel(s);
      select.appendChild(opt);
    }
    const addOpt = document.createElement('option');
    addOpt.value = NEW_SESSION_VALUE;
    addOpt.textContent = t("sftp.new_connection");
    select.appendChild(addOpt);
    // Preselect: explicit id (just connected), else ?session= deep link, else the first session, else “new connection”. 优先选刚连上的，其次 ?session= 指定的会话，再次第一个会话，都没有则新建连接。
    const params = new URLSearchParams(location.search);
    const wanted = preselectId || params.get('session');
    let chosen = null;
    if (wanted && this.sessions.some((s) => s.session_id === wanted)) chosen = wanted;
    else if (this.sessions.length) chosen = this.sessions[0].session_id;
    if (chosen) {
      select.value = chosen;
      this.sessionId = chosen;
      this._showConnect(false);
      this._updateSessionInfo();
      this.load();
    } else {
      select.value = NEW_SESSION_VALUE;
      this.sessionId = null;
      this._showConnect(true);
      this._showNeedSession();
    }
  }

  _updateSessionInfo() {
    const info = $('sftp-session-info');
    const s = this.sessions.find((x) => x.session_id === this.sessionId);
    info.textContent = s ? this._sessionLabel(s) : '';
    $('btn-close-session').disabled = !this.sessionId;
  }

  _showConnect(show) {
    $('sftp-connect').hidden = !show;
    if (show) {
      this.loadHosts();
      this.loadInstances();
    }
  }

  _showNeedSession() {
    const listEl = $('sftp-list');
    listEl.innerHTML = `<div class="sftp-empty">${escapeHtml(t("sftp.need_session"))}</div>`;
    $('sftp-breadcrumb').innerHTML = '';
    $('sftp-status').textContent = '';
    $('sftp-up').disabled = true;
    this.currentPath = null;
    this.home = null;
    this.entries = [];
    this._updateSessionInfo();
  }

  async closeSession() {
    if (!this.sessionId) return;
    try {
      await this._api(`/api/ssh/sessions/${this.sessionId}`, { method: 'DELETE' });
      showToast(t("sftp.session_closed"));
    } catch (err) {
      showToast(err.message, 'error');
    }
    this.sessionId = null;
    this.currentPath = null;
    this.loadSessions();
  }

  // ---------- 新建连接 ----------

  async loadHosts() {
    try {
      const data = await this._api('/api/hosts');
      this.hosts = Array.isArray(data) ? data : (data.hosts || []);
      const select = $('sftp-host-select');
      select.innerHTML = `<option value="">${escapeHtml(t("sftp.manual_input"))}</option>`;
      for (const h of this.hosts) {
        const opt = document.createElement('option');
        opt.value = h.id;
        opt.textContent = `${h.name || h.host} (${h.host})`;
        select.appendChild(opt);
      }
    } catch (e) { /* /api/hosts 未就绪时只用手动输入 */ }
  }

  async loadInstances() {
    const col = $('sftp-instance-col');
    const select = $('sftp-instance-select');
    const btn = $('btn-connect-instance');
    try {
      const data = await this._api('/api/instances');
      this.instances = data.instances || [];
      this.instanceProfile = data.profile || null;
      this.instanceRegion = data.region || null;
    } catch (e) {
      this.instances = [];
    }
    if (!this.instances.length) {
      // No instances (or the list API is unavailable): hide the instance column, manual connect still works. 没有实例（或列表接口不可用）：隐藏实例直连列，手动连接仍可用。
      if (col) col.hidden = true;
      return;
    }
    if (col) col.hidden = false;
    select.innerHTML = '';
    for (const inst of this.instances) {
      const opt = document.createElement('option');
      opt.value = inst.id;
      const name = inst.name || inst.id;
      opt.textContent = inst.publicIp ? `${name} (${inst.publicIp})` : name;
      select.appendChild(opt);
    }
    btn.disabled = false;
  }

  /** 连接成功后：清密码、收起新建面板、重拉会话列表并选中新会话、打开家目录。 */
  async _finishConnect(data) {
    $('sftp-password').value = '';
    const errEl = $('sftp-connect-error');
    errEl.classList.add('hidden');
    this._showConnect(false);
    await this.loadSessions(data && data.session_id);
    if (data) {
      showToast(t("sftp.connected", { label: `${data.username || 'root'}@${data.host || ''}` }));
    }
  }

  async connectInstance() {
    const select = $('sftp-instance-select');
    const instanceId = select.value;
    if (!instanceId) return;
    const errEl = $('sftp-connect-error');
    errEl.classList.add('hidden');
    const attempt = async () => {
      const resp = await fetch('/api/ssh/connect-instance', {
        method: 'POST',
        headers: Object.assign({ 'Content-Type': 'application/json' }, await MBot.csrfHeaders()),
        body: JSON.stringify({
          instance_id: instanceId,
          profile: this.instanceProfile,
          region: this.instanceRegion,
        }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        const err = new Error(data.detail || data.error || t("sftp.connect_failed", { error: '' }));
        err.data = data;
        err.status = resp.status;
        throw err;
      }
      return data;
    };
    try {
      const data = await attempt();
      await this._finishConnect(data);
    } catch (err) {
      // Unknown/changed host key: show the fingerprint, confirm, retry once. 未知/变更的主机密钥：弹指纹确认，确认后重连一次。
      if (err.data && MBot.confirmHostKey && await MBot.confirmHostKey(err.data)) {
        try {
          const data = await attempt();
          await this._finishConnect(data);
          return;
        } catch (err2) { err = err2; }
      }
      errEl.textContent = err.message;
      errEl.classList.remove('hidden');
    }
  }

  async connectManual() {
    const errEl = $('sftp-connect-error');
    errEl.classList.add('hidden');
    const form = {
      hostId: $('sftp-host-select').value || null,
      host: $('sftp-host').value.trim(),
      port: parseInt($('sftp-port').value, 10) || 22,
      username: $('sftp-username').value.trim(),
      password: $('sftp-password').value || null,
      keyPath: $('sftp-key-path').value.trim() || null,
    };
    if (!form.hostId && !form.host) {
      errEl.textContent = t("sftp.host_required");
      errEl.classList.remove('hidden');
      return;
    }
    const body = {};
    if (form.hostId) body.host_id = form.hostId;
    body.host = form.host;
    body.port = form.port;
    body.username = form.username;
    if (form.password) body.password = form.password;
    if (form.keyPath) body.key_path = form.keyPath;
    const attempt = async () => {
      const resp = await fetch('/api/ssh/connect', {
        method: 'POST',
        headers: Object.assign({ 'Content-Type': 'application/json' }, await MBot.csrfHeaders()),
        body: JSON.stringify(body),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        const err = new Error(data.detail || data.error || t("sftp.connect_failed", { error: '' }));
        err.data = data;
        err.status = resp.status;
        throw err;
      }
      return data;
    };
    try {
      const data = await attempt();
      await this._finishConnect(data);
    } catch (err) {
      if (err.data && MBot.confirmHostKey && await MBot.confirmHostKey(err.data)) {
        try {
          const data = await attempt();
          await this._finishConnect(data);
          return;
        } catch (err2) { err = err2; }
      }
      errEl.textContent = err.message;
      errEl.classList.remove('hidden');
    }
  }

  // ---------- 文件浏览 ----------

  async load(path) {
    const sid = this.sessionId;
    if (!sid) {
      this._showNeedSession();
      return;
    }
    const listEl = $('sftp-list');
    listEl.innerHTML = `<div class="sftp-empty">${escapeHtml(t("sftp.loading"))}</div>`;
    try {
      const url = `/api/ssh/sessions/${sid}/sftp/list` +
        (path ? `?path=${encodeURIComponent(path)}` : '');
      const data = await this._api(url);
      this.currentPath = data.path;
      this.home = data.home || data.path;
      this.entries = data.entries || [];
      this._renderBreadcrumb();
      this._renderList();
      $('sftp-status').textContent =
        t("sftp.status", { count: this.entries.length, path: this.currentPath });
    } catch (err) {
      // Session gone (404) or SSH dead (502): refresh the session list so the user can pick another one. 会话没了（404）或 SSH 已断（502）：重拉会话列表，让用户换一个。
      if (err.status === 404 || err.status === 502) {
        showToast(err.message, 'error');
        this.sessionId = null;
        this.loadSessions();
        return;
      }
      listEl.innerHTML = '';
      const div = document.createElement('div');
      div.className = 'sftp-empty sftp-error';
      div.textContent = err.message;
      listEl.appendChild(div);
      $('sftp-status').textContent = '';
    }
  }

  _renderBreadcrumb() {
    const bar = $('sftp-breadcrumb');
    bar.innerHTML = '';
    const path = this.currentPath || this.home || '/';
    // The home directory is the root: it shows as “家目录” and each level below is clickable. 家目录为根：显示“家目录”，其下各级可点。
    const homeBtn = document.createElement('button');
    homeBtn.className = 'sftp-crumb';
    homeBtn.textContent = t("sftp.home_dir");
    homeBtn.addEventListener('click', () => this.load(this.home));
    bar.appendChild(homeBtn);
    if (path !== this.home && this.home && path.startsWith(this.home)) {
      const rest = path.slice(this.home.length).split('/').filter(Boolean);
      let acc = this.home;
      for (const part of rest) {
        const sep = document.createElement('span');
        sep.className = 'sftp-crumb-sep';
        sep.textContent = '/';
        bar.appendChild(sep);
        acc = sftpJoin(acc, part);
        const btn = document.createElement('button');
        btn.className = 'sftp-crumb';
        btn.textContent = part;
        const target = acc;
        btn.addEventListener('click', () => this.load(target));
        bar.appendChild(btn);
      }
    }
    $('sftp-up').disabled = !this.home || path === this.home;
  }

  _renderList() {
    const listEl = $('sftp-list');
    listEl.innerHTML = '';
    if (!this.entries.length) {
      const div = document.createElement('div');
      div.className = 'sftp-empty';
      div.textContent = t("sftp.empty_dir");
      listEl.appendChild(div);
      return;
    }
    for (const entry of this.entries) {
      const row = document.createElement('div');
      row.className = 'sftp-row' + (entry.is_dir ? ' sftp-row-dir' : '');
      if (entry.outside_home) row.classList.add('sftp-row-outside');
      if (entry.broken) row.classList.add('sftp-row-broken');

      const nameEl = document.createElement('span');
      nameEl.className = 'sftp-name';
      nameEl.textContent = entry.name + (entry.is_dir ? '/' : '') +
        (entry.is_symlink ? ' →' : '') + (entry.broken ? t("sftp.broken_link") : '');
      nameEl.title = entry.permissions || '';
      row.appendChild(nameEl);

      const sizeEl = document.createElement('span');
      sizeEl.className = 'sftp-size';
      sizeEl.textContent = entry.is_dir ? '--' : fmtSize(entry.size);
      row.appendChild(sizeEl);

      const timeEl = document.createElement('span');
      timeEl.className = 'sftp-time';
      timeEl.textContent = fmtTime(entry.mtime);
      row.appendChild(timeEl);

      const actions = document.createElement('span');
      actions.className = 'sftp-actions';
      const fullPath = sftpJoin(this.currentPath, entry.name);
      if (!entry.is_dir && !entry.outside_home && !entry.broken) {
        const dl = document.createElement('button');
        dl.className = 'sftp-action';
        dl.textContent = t("sftp.download");
        dl.addEventListener('click', (e) => { e.stopPropagation(); this.download(fullPath); });
        actions.appendChild(dl);
      }
      if (!entry.outside_home) {
        const rn = document.createElement('button');
        rn.className = 'sftp-action';
        rn.textContent = t("sftp.rename");
        rn.addEventListener('click', (e) => { e.stopPropagation(); this.rename(entry.name); });
        actions.appendChild(rn);
      }
      const del = document.createElement('button');
      del.className = 'sftp-action sftp-action-danger';
      del.textContent = t("sftp.delete");
      del.addEventListener('click', (e) => { e.stopPropagation(); this.deleteEntry(entry); });
      actions.appendChild(del);
      row.appendChild(actions);

      if (entry.outside_home) {
        row.title = t("sftp.symlink_outside");
      } else if (entry.is_dir && !entry.broken) {
        row.title = t("sftp.dblclick_dir");
        row.addEventListener('dblclick', () => this.load(fullPath));
      } else if (!entry.is_dir && !entry.broken) {
        row.title = t("sftp.dblclick_file");
        row.addEventListener('dblclick', () => this.openFile(entry, fullPath));
      }
      listEl.appendChild(row);
    }
  }

  download(path) {
    const sid = this.sessionId;
    if (!sid) return;
    const a = document.createElement('a');
    a.href = `/api/ssh/sessions/${sid}/sftp/download?path=${encodeURIComponent(path)}`;
    a.download = '';
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  openFile(entry, fullPath) {
    const ext = (entry.name.split('.').pop() || '').toLowerCase();
    const isText = !entry.name.includes('.') || SFTP_TEXT_EXTS.has(ext);
    if (isText && entry.size <= SFTP_MAX_EDIT) this.openEditor(fullPath);
    else this.download(fullPath);
  }

  async uploadFiles(files) {
    const sid = this.sessionId;
    if (!sid || !files.length) return;
    for (const file of files) {
      // Large files use chunked upload (with a progress bar, cancellable); small files use the original single upload. 大文件走分块上传（带进度条，可取消）；小文件走原单次上传。
      if (file.size > CHUNKED_UPLOAD_THRESHOLD) {
        await this._uploadChunked(sid, file);
      } else {
        $('sftp-status').textContent = t("sftp.uploading", { name: file.name });
        try {
          const form = new FormData();
          form.append('file', file);
          const url = `/api/ssh/sessions/${sid}/sftp/upload` +
            `?path=${encodeURIComponent(this.currentPath || '')}`;
          await this._api(url, { method: 'POST', body: form });
          showToast(t("sftp.uploaded", { name: file.name }));
        } catch (err) {
          showToast(t("sftp.upload_failed", { name: file.name, error: err.message }), 'error');
        }
      }
    }
    this.load(this.currentPath);
  }

  /** 分块上传：init -> chunk 逐块 -> complete，进度条实时更新；点取消则发 cancel（带 confirm=true）删临时分块。 */
  async _uploadChunked(sid, file) {
    const progressEl = $('sftp-upload-progress');
    const nameEl = $('sftp-upload-name');
    const fillEl = $('sftp-upload-fill');
    const textEl = $('sftp-upload-text');
    const cancelBtn = $('sftp-upload-cancel');
    const base = `/api/ssh/sessions/${sid}/sftp/upload`;
    const showProgress = (received, total) => {
      const pct = total > 0 ? Math.min(100, Math.round((received / total) * 100)) : 0;
      fillEl.style.width = `${pct}%`;
      textEl.textContent = `${fmtSize(received)} / ${fmtSize(total)}（${pct}%）`;
      $('sftp-status').textContent = t("sftp.uploading_pct", { name: file.name, pct: pct });
    };
    let uploadId = null;
    let cancelled = false;
    const onCancel = () => { cancelled = true; };
    cancelBtn.addEventListener('click', onCancel, { once: true });
    try {
      progressEl.hidden = false;
      nameEl.textContent = file.name;
      showProgress(0, file.size);
      const init = await this._api(`${base}/init`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          filename: file.name,
          size: file.size,
          path: this.currentPath || '',
        }),
      });
      uploadId = init.uploadId;
      const chunkSize = init.chunkSize || (1024 * 1024);
      const totalChunks = init.totalChunks || Math.ceil(file.size / chunkSize);
      for (let i = 0; i < totalChunks; i++) {
        if (cancelled) throw new Error('__cancelled__');
        const start = i * chunkSize;
        const blob = file.slice(start, Math.min(file.size, start + chunkSize));
        const form = new FormData();
        form.append('file', blob, file.name);
        const progress = await this._api(
          `${base}/chunk?uploadId=${encodeURIComponent(uploadId)}&chunkIndex=${i}`,
          { method: 'POST', body: form });
        showProgress(progress.receivedBytes || 0, progress.totalBytes || file.size);
      }
      if (cancelled) throw new Error('__cancelled__');
      await this._api(`${base}/complete`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ uploadId }),
      });
      showToast(t("sftp.uploaded", { name: file.name }));
    } catch (err) {
      if (err.message === '__cancelled__' && uploadId) {
        // User cancelled: call cancel to delete the temp chunks (needs confirm=true). 用户取消：调 cancel 删临时分块（需 confirm=true）。
        try {
          await this._api(`${base}/cancel`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ uploadId, confirm: true }),
          });
        } catch (e) { /* 取消失败时临时分块由后端超期清理兜底 */ }
        showToast(t("sftp.upload_cancelled", { name: file.name }));
      } else {
        showToast(t("sftp.upload_failed", { name: file.name, error: err.message }), 'error');
      }
    } finally {
      cancelBtn.removeEventListener('click', onCancel);
      progressEl.hidden = true;
      fillEl.style.width = '0%';
    }
  }

  async deleteEntry(entry) {
    const sid = this.sessionId;
    if (!sid) return;
    const fullPath = sftpJoin(this.currentPath, entry.name);
    // In-page two-step confirm (never window.confirm): non-empty dirs are refused by the backend, say so up front. 页面内两步确认（不用原生 confirm）：非空目录后端会拒绝，先说清楚。
    const bodyHtml = '<p>' + escapeHtml(t("sftp.delete_confirm", { name: entry.name })) + '</p>' +
      (entry.is_dir ? '<p>' + escapeHtml(t("sftp.delete_dir_tip")) + '</p>' : '');
    const ok = await MBot.confirmDialog(t("sftp.delete_title"), bodyHtml, t("sftp.delete"), true);
    if (!ok) return;
    try {
      await this._api(
        `/api/ssh/sessions/${sid}/sftp?path=${encodeURIComponent(fullPath)}`,
        { method: 'DELETE' });
      showToast(t("sftp.deleted", { name: entry.name }));
      this.load(this.currentPath);
    } catch (err) {
      showToast(t("sftp.delete_failed", { error: err.message }), 'error');
    }
  }

  async rename(oldName) {
    const sid = this.sessionId;
    if (!sid) return;
    const newName = await promptText(t("sftp.rename_title"), t("sftp.rename_name"), oldName);
    if (!newName || newName === oldName) return;
    if (newName.includes('/') || newName === '.' || newName === '..') {
      showToast(t("sftp.rename_invalid"), 'error');
      return;
    }
    try {
      await this._api(`/api/ssh/sessions/${sid}/sftp/rename`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          src: sftpJoin(this.currentPath, oldName),
          dst: sftpJoin(this.currentPath, newName),
        }),
      });
      showToast(t("sftp.renamed"));
      this.load(this.currentPath);
    } catch (err) {
      showToast(t("sftp.rename_failed", { error: err.message }), 'error');
    }
  }

  async mkdir() {
    const sid = this.sessionId;
    if (!sid) return;
    const name = await promptText(t("sftp.mkdir_title"), t("sftp.mkdir_name"), '');
    if (!name) return;
    if (name.includes('/') || name === '.' || name === '..') {
      showToast(t("sftp.rename_invalid"), 'error');
      return;
    }
    try {
      await this._api(`/api/ssh/sessions/${sid}/sftp/mkdir`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: this.currentPath, name }),
      });
      showToast(t("sftp.mkdir_done", { name: name }));
      this.load(this.currentPath);
    } catch (err) {
      showToast(t("sftp.mkdir_failed", { error: err.message }), 'error');
    }
  }

  async openEditor(path) {
    const sid = this.sessionId;
    if (!sid) return;
    try {
      const data = await this._api(
        `/api/ssh/sessions/${sid}/sftp/file?path=${encodeURIComponent(path)}`);
      this.editingPath = data.path;
      $('sftp-editor-title').textContent = t("sftp.edit_file", { path: data.path });
      $('sftp-editor-text').value = data.content;
      $('sftp-editor-error').classList.add('hidden');
      $('sftp-editor-modal').classList.remove('hidden');
      $('sftp-editor-text').focus();
    } catch (err) {
      showToast(t("sftp.open_failed", { error: err.message }), 'error');
    }
  }

  async saveEditor() {
    const sid = this.sessionId;
    if (!sid || !this.editingPath) return;
    const errEl = $('sftp-editor-error');
    errEl.classList.add('hidden');
    try {
      await this._api(`/api/ssh/sessions/${sid}/sftp/file`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          path: this.editingPath,
          content: $('sftp-editor-text').value,
        }),
      });
      $('sftp-editor-modal').classList.add('hidden');
      showToast(t("sftp.saved"));
      this.load(this.currentPath);
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove('hidden');
    }
  }

  _bindUI() {
    document.querySelectorAll('[data-close]').forEach((btn) => {
      btn.addEventListener('click', () => $(btn.dataset.close).classList.add('hidden'));
    });
    $('sftp-session-select').addEventListener('change', (e) => {
      const value = e.target.value;
      if (value === NEW_SESSION_VALUE) {
        this.sessionId = null;
        this._showConnect(true);
        this._showNeedSession();
      } else {
        this.sessionId = value;
        this._showConnect(false);
        this._updateSessionInfo();
        this.load();
      }
    });
    $('btn-close-session').addEventListener('click', () => this.closeSession());
    $('btn-connect-instance').addEventListener('click', () => this.connectInstance());
    $('btn-connect-manual').addEventListener('click', () => this.connectManual());
    // A saved host was selected -> auto-fill host/port/username. 选了已保存主机 -> 自动填 host/port/username。
    $('sftp-host-select').addEventListener('change', (e) => {
      const host = this.hosts.find((h) => String(h.id) === e.target.value);
      if (!host) return;
      $('sftp-host').value = host.host || '';
      $('sftp-port').value = host.port || 22;
      $('sftp-username').value = host.username || 'root';
      if (host.key_path) $('sftp-key-path').value = host.key_path;
    });
    $('btn-refresh').addEventListener('click', () => {
      if (this.sessionId) this.load(this.currentPath);
      else this.loadSessions();
    });
    $('sftp-refresh').addEventListener('click', () => this.load(this.currentPath));
    $('sftp-up').addEventListener('click', () => {
      if (!this.currentPath || !this.home || this.currentPath === this.home) return;
      const parent = this.currentPath.replace(/\/[^/]+\/?$/, '') || '/';
      this.load(parent);
    });
    $('sftp-mkdir').addEventListener('click', () => this.mkdir());
    $('sftp-upload-btn').addEventListener('click', () => $('sftp-file-input').click());
    $('sftp-file-input').addEventListener('change', (e) => {
      this.uploadFiles(e.target.files);
      e.target.value = '';  // Allow re-selecting the same file to upload it again. 允许重复选同一文件再次上传。
    });
    const browser = $('sftp-browser');
    browser.addEventListener('dragover', (e) => {
      e.preventDefault();
      browser.classList.add('sftp-dragover');
    });
    browser.addEventListener('dragleave', () => browser.classList.remove('sftp-dragover'));
    browser.addEventListener('drop', (e) => {
      e.preventDefault();
      browser.classList.remove('sftp-dragover');
      this.uploadFiles(e.dataTransfer.files);
    });
    $('sftp-editor-save').addEventListener('click', () => this.saveEditor());
  }
}

// ---------- 页面初始化 ----------
document.addEventListener('DOMContentLoaded', () => {
  window.sftpPage = new SFTPPage();
});
