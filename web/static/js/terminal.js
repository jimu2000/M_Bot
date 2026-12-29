// SSH terminal frontend: multi-tab xterm.js + WebSocket. SSH 终端前端：多标签 xterm.js + WebSocket。
// Backend protocol, see web/ssh.py: input/resize/ping upstream, output (base64)/closed downstream. 后端协议见 web/ssh.py：input/resize/ping 上行，output（base64）/closed 下行。
// Reconnect after a drop: first replay output via the snapshot API, then reattach the WebSocket. 断线重连：先调 snapshot 接口回放输出，再重新接上 WebSocket。

'use strict';

var I18n = window.MBotI18n;
var MBot = window.MBot;  // app.js 暴露的工具对象；显式取一份，裸 MBot 在 Node 测试桩里解析不到 window 全局。
function t(key, params) { return I18n ? I18n.t(key, params) : key; }

// ---------- 配置 ----------
const MAX_RECONNECT = 3;  // Max automatic WebSocket reconnect attempts after a drop. WebSocket 断线自动重连次数。
const RECONNECT_DELAYS = [1000, 2000, 3000];  // Wait before each reconnect (milliseconds). 每次重连的等待（毫秒）。
const STATS_INTERVAL_MS = 5000;  // /api/system poll interval. /api/system 轮询间隔。

// ---------- 小工具 ----------
function $(id) { return document.getElementById(id); }

function showToast(text, ms = 3000) {
  const toast = $('toast');
  toast.textContent = text;
  toast.classList.remove('hidden');
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => toast.classList.add('hidden'), ms);
}

/** base64 -> Uint8Array（终端输出可能含二进制/控制字符，后端用 base64 包一层）。 */
function b64ToBytes(b64) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return bytes;
}

function wsUrl(sessionId) {
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${proto}//${location.host}/ws/ssh/${sessionId}`;
}

// CSRF: write requests carry X-CSRF-Token (see MBot.csrfToken in app.js).
// CSRF：写请求带 X-CSRF-Token（见 app.js 的 MBot.csrfToken）。
async function _csrfHeaders() {
  const token = await MBot.csrfToken();
  return token ? { 'X-CSRF-Token': token } : {};
}

// ---------- 多行粘贴确认弹窗（返回 Promise<boolean>） ----------
function confirmPaste(lineCount) {
  return new Promise((resolve) => {
    const modal = $('paste-modal');
    $('paste-modal-text').textContent =
      t("terminal.paste_lines", {count: lineCount});
    modal.classList.remove('hidden');
    const done = (ok) => {
      modal.classList.add('hidden');
      $('paste-confirm').onclick = null;
      $('paste-cancel').onclick = null;
      resolve(ok);
    };
    $('paste-confirm').onclick = () => done(true);
    $('paste-cancel').onclick = () => done(false);
  });
}

// ---------- 串行控制台自动登录 ----------
// Auto-login for the serial console: the flow watches the serial output
// for the getty prompts and types them ("login:" -> "root", "Password:" ->
// password). S2 (2026-11-29 audit): the boot password is never returned
// to the browser any more (GET /password only returns has_root_password),
// so the saved-password auto-login is disabled and the console asks for
// the password / leaves manual typing (setupConsoleAutoLogin already
// handles a null password that way). 串行控制台自动登录：盯串口输出的
// getty 提示自动输入。S2（2026-11-29 审计）之后密码不再返回给浏览器
// （GET /password 只返回 has_root_password），保存密码自动登录已停用，
// 由控制台问密码/手动输入（setupConsoleAutoLogin 本来就处理 null 密码）。
async function fetchSavedRootPassword(instanceId) {
  // S2: the password is never sent to the browser after creation, so there
  // is nothing to fetch; return null so the caller falls back to asking
  // for the password / manual typing. S2：密码创建后不再发给浏览器，无可
  // 取回，返回 null 让调用方走问密码/手动输入。
  return null;
}

function setupConsoleAutoLogin(tab, instanceId) {
  tab.autoLogin = {
    stage: 'idle', password: null, triedModified: false, buf: '',
    resultTimer: null,
  };
  fetchSavedRootPassword(instanceId).then((pw) => {
    if (tab.closed) return;
    if (!pw) {
      tab.term.write('\r\n\x1b[33m[' + t("terminal.console_no_saved_password") + ']\x1b[0m\r\n');
      tab.autoLogin.stage = 'done';
      return;
    }
    tab.autoLogin.password = pw;
    tab.autoLogin.stage = 'wait-login';
    // The login prompt may already be on screen (the poke "\r" was sent
    // on connect); re-scan what arrived so far. 登录提示可能已经打出
    // 来了（连上时已发过回车），把已收到的输出再扫一遍。
    scanConsoleOutput(tab, '');
  });
}

function sendConsoleInput(tab, data) {
  if (tab.closed || !tab.ws || tab.ws.readyState !== WebSocket.OPEN) return;
  tab.ws.send(JSON.stringify({ type: 'input', data }));
}

/** Scan new serial output for getty prompts and drive the auto-login state machine. 扫新到的串口输出，找 getty 提示并推进自动登录状态机。 */
function scanConsoleOutput(tab, text) {
  const al = tab.autoLogin;
  if (!al || al.stage === 'done' || al.stage === 'idle') return;
  // Keep only the tail (prompts are at the end; a full buffer would
  // re-match old prompts). 只留尾巴（提示总在末尾；整段留着会反复命中旧提示）。
  al.buf = (al.buf + text).slice(-2000);
  const tail = al.buf.replace(/\x1b\[[0-9;]*[A-Za-z]/g, '');
  if (al.stage === 'wait-login') {
    if (/(?:^|[\r\n])[^:\r\n]*login:\s*$/i.test(tail)) {
      al.buf = '';
      al.stage = 'wait-password';
      sendConsoleInput(tab, 'root\r');
    }
  } else if (al.stage === 'wait-password') {
    if (/password:\s*$/i.test(tail)) {
      al.buf = '';
      al.stage = 'wait-result';
      sendConsoleInput(tab, al.password + '\r');
      // If nothing says failure within 2.5s, assume the login worked.
      // 2.5 秒内没出现失败信号，就当登录成功了。
      clearTimeout(al.resultTimer);
      al.resultTimer = setTimeout(() => {
        if (tab.autoLogin && tab.autoLogin.stage === 'wait-result') {
          tab.autoLogin.stage = 'done';
          tab.term.write('\r\n\x1b[32m[' + t("terminal.console_auto_login_done") + ']\x1b[0m\r\n');
          // Auto-press Enter once so the shell prints a fresh prompt
          // (and any command typed during login runs instead of sitting
          // unexecuted). 登录成功后自动回车一下，让 shell 刷出新提示符
          //（登录过程中已打好的命令也会随之执行，不用再手动按回车）。
          sendConsoleInput(tab, '\r');
        }
      }, 2500);
    }
  } else if (al.stage === 'wait-result') {
    if (/login incorrect/i.test(tail) || /(?:^|[\r\n])[^:\r\n]*login:\s*$/i.test(tail)) {
      clearTimeout(al.resultTimer);
      al.buf = '';
      if (!al.triedModified) {
        // First failure: the password was probably changed after boot;
        // ask once for the modified password and retry. 第一次失败：
        // 密码可能在开机后改过，问一次修改后的密码再试。
        al.triedModified = true;
        const modified = window.prompt(
          t("terminal.console_password_prompt"));
        if (modified) {
          al.password = modified;
          al.stage = 'wait-login';
          // The login prompt is already on screen; poke it so the
          // scanner sees it again. 登录提示已经在屏上了，发个回车让
          // 扫描器重新看到它。
          sendConsoleInput(tab, '\r');
        } else {
          al.stage = 'done';
          tab.term.write('\r\n\x1b[33m[' + t("terminal.console_auto_login_cancelled") + ']\x1b[0m\r\n');
        }
      } else {
        al.stage = 'done';
        tab.term.write('\r\n\x1b[31m[' + t("terminal.console_auto_login_failed") + ']\x1b[0m\r\n');
      }
    }
  }
}

// ---------- 终端管理器：每标签一个 xterm 实例 + 一条 WebSocket ----------
class TerminalManager {
  constructor() {
    this.tabs = new Map();  // sessionId -> {term, fit, ws, label, el, tabEl, reconnects, closed}. sessionId -> {term, fit, ws, label, el, tabEl, reconnects, closed}。
    this.activeId = null;
    this.hosts = [];  // Saved hosts read from /api/hosts. /api/hosts 读到的已保存主机。
    this.statsTimer = null;
  }

  // ----- 标签页 -----
  // opts.console: serial-console tab (opened via ?session=, see the bottom
  // of this file) — on the first WebSocket connect it sends one bare "\r"
  // so getty prints the login prompt without the user having to press
  // Enter first. opts.console：串行控制台标签（经 ?session= 打开，见本文件
  // 底部）——首次 WS 连上时主动发一个回车，让 getty 直接打出 login 提示，
  // 不用用户先按回车。
  openTab(sessionId, label, opts) {
    const container = $('terminal-container');
    const pane = document.createElement('div');
    pane.className = 'terminal-pane';
    pane.id = `pane-${sessionId}`;
    container.appendChild(pane);

    const term = new Terminal({
      cursorBlink: true,
      fontSize: 14,
      fontFamily: '"JetBrains Mono", "Fira Code", Menlo, Consolas, monospace',
      theme: { background: '#05060d', foreground: '#d6dae8' },
      allowProposedApi: true,
    });
    const fit = new FitAddon.FitAddon();
    term.loadAddon(fit);
    term.open(pane);
    fit.fit();

    const tab = {
      term, fit, ws: null, label, el: pane,
      tabEl: this._createTabElement(sessionId, label),
      reconnects: 0, closed: false,
      isConsole: !!(opts && opts.console),
      consolePoked: false,
      autoLogin: null,
    };
    this.tabs.set(sessionId, tab);
    this.switchTab(sessionId);
    // Serial console auto-login: the instance OCID comes in opts (see the
    // ?session= handler at the bottom); fetch the saved boot root password
    // and type the login prompts automatically. 串行控制台自动登录：实
    // 例 OCID 从 opts 传进来（见底部 ?session= 处理），取保存的开机 root
    // 密码自动输登录提示。
    if (tab.isConsole && opts && opts.instanceId) {
      setupConsoleAutoLogin(tab, opts.instanceId);
    }

    // Keyboard input: single chars are sent directly; multi-line content (paste) goes through paste protection. 键盘输入：单字符直接发；多行内容（粘贴）走粘贴保护。
    // Note: xterm.js paste arrives via onData as one whole block, unlike per-key typing, so checking "contains multiple lines" in onData is enough to catch multi-line pastes. 说明：xterm.js 的粘贴经 onData 以整块文本到达，区别于逐字按键，因此在 onData 里按“是否含多行”判断即可拦截多行粘贴。
    term.onData(async (data) => {
      if (tab.closed || !tab.ws || tab.ws.readyState !== WebSocket.OPEN) return;
      const lines = data.split(/\r\n|\r|\n/).filter((l) => l.length > 0);
      if (lines.length > 1) {
        const ok = await confirmPaste(lines.length);
        if (tab.closed || !tab.ws || tab.ws.readyState !== WebSocket.OPEN) return;
        if (ok) {
          // Confirm: convert newlines to Enter so the remote side executes line by line. 确认执行：换行转回车，让远端逐行执行。
          tab.ws.send(JSON.stringify({
            type: 'input', data: data.replace(/\r\n|\n/g, '\r'),
          }));
        } else {
          // Cancel: paste only the first line of text, without Enter, without executing. 取消：只粘贴第一行文本，不带回车，不执行。
          tab.ws.send(JSON.stringify({ type: 'input', data: lines[0] }));
        }
      } else {
        tab.ws.send(JSON.stringify({ type: 'input', data }));
      }
    });

    term.onResize(({ cols, rows }) => {
      if (tab.ws && tab.ws.readyState === WebSocket.OPEN) {
        tab.ws.send(JSON.stringify({ type: 'resize', cols, rows }));
      }
    });

    this._connectWS(sessionId);
    return tab;
  }

  _createTabElement(sessionId, label) {
    const tabEl = document.createElement('div');
    tabEl.className = 'tab';
    tabEl.innerHTML =
      `<span class="tab-dot"></span><span class="tab-label"></span>` +
      `<button class="tab-close" title="${t("terminal.close_session")}">×</button>`;
    tabEl.querySelector('.tab-label').textContent = label;
    tabEl.addEventListener('click', (e) => {
      if (e.target.classList.contains('tab-close')) {
        this.closeTab(sessionId);
      } else {
        this.switchTab(sessionId);
      }
    });
    $('tab-list').appendChild(tabEl);
    return tabEl;
  }

  switchTab(sessionId) {
    this.activeId = sessionId;
    for (const [id, tab] of this.tabs) {
      const active = id === sessionId;
      tab.el.classList.toggle('hidden', !active);
      tab.tabEl.classList.toggle('active', active);
      if (active) {
        tab.fit.fit();
        tab.term.focus();
      }
    }
    $('terminal-empty').classList.add('hidden');
    this._refreshStats();
    // When the SFTP panel is open, switching tabs refreshes the file list for the new session. SFTP 面板开着时，切标签要按新会话刷新文件列表。
    if (sftpPanel && sftpPanel.isOpen()) sftpPanel.load();
  }

  async closeTab(sessionId) {
    const tab = this.tabs.get(sessionId);
    if (!tab) return;
    tab.closed = true;
    if (tab.ws) tab.ws.close();
    tab.term.dispose();
    tab.el.remove();
    tab.tabEl.remove();
    this.tabs.delete(sessionId);
    try {
      await fetch(`/api/ssh/sessions/${sessionId}`, { method: 'DELETE', headers: await _csrfHeaders() });
    } catch (e) { /* 后端会话由空闲清理兜底 */ }
    if (this.activeId === sessionId) {
      const next = this.tabs.keys().next();
      if (!next.done) this.switchTab(next.value);
      else {
        this.activeId = null;
        $('terminal-empty').classList.remove('hidden');
        $('sys-stats').classList.add('hidden');
        if (sftpPanel && sftpPanel.isOpen()) sftpPanel.close();
      }
    }
  }

  // ----- WebSocket -----
  _connectWS(sessionId) {
    const tab = this.tabs.get(sessionId);
    if (!tab || tab.closed) return;
    const ws = new WebSocket(wsUrl(sessionId));
    tab.ws = ws;

    ws.onopen = () => {
      tab.reconnects = 0;
      tab.tabEl.classList.remove('reconnecting', 'disconnected');
      ws.send(JSON.stringify({
        type: 'resize', cols: tab.term.cols, rows: tab.term.rows,
      }));
      // Serial console: nudge getty once so the login prompt appears
      // without the user typing. Only on the first connect, never on a
      // reconnect (a bare "\r" at a shell prompt is harmless, but at a
      // login prompt it would submit an empty username, and mid-login it
      // could submit an empty password). 串行控制台：首次连上时发一个回车
      // 唤出 login 提示；重连时不再发（shell 下回车无害，但 login 提示下会
      // 提交空用户名、登录途中会提交空密码）。
      if (tab.isConsole && !tab.consolePoked) {
        tab.consolePoked = true;
        ws.send(JSON.stringify({ type: 'input', data: '\r' }));
      }
    };

    ws.onmessage = (event) => {
      let msg;
      try { msg = JSON.parse(event.data); } catch (e) { return; }
      if (msg.type === 'output' && msg.data) {
        const bytes = b64ToBytes(msg.data);
        tab.term.write(bytes);
        // Serial console auto-login: scan the output for getty prompts.
        // 串行控制台自动登录：扫输出里的 getty 提示。
        if (tab.isConsole && tab.autoLogin) {
          let text = '';
          try { text = new TextDecoder('utf-8', { fatal: false }).decode(bytes); } catch (e) { /* binary output: ignore */ }
          if (text) scanConsoleOutput(tab, text);
        }
      } else if (msg.type === 'closed') {
        tab.term.write('\r\n\x1b[1;31m[' + t("terminal.session_closed", {reason: msg.reason || ''}) + ']\x1b[0m\r\n');
        tab.tabEl.classList.add('disconnected');
      }
      // pong: heartbeat reply, nothing to do. pong：心跳回应，无需处理。
    };

    ws.onclose = () => {
      if (tab.closed) return;
      tab.tabEl.classList.add('reconnecting');
      this._reconnect(sessionId);
    };

    ws.onerror = () => { /* 出错后 onclose 会触发重连 */ };
  }

  /** 断线自动重连：先调 snapshot 回放输出，再重新接上 WebSocket。 */
  async _reconnect(sessionId) {
    const tab = this.tabs.get(sessionId);
    if (!tab || tab.closed) return;
    if (tab.reconnects >= MAX_RECONNECT) {
      tab.tabEl.classList.remove('reconnecting');
      tab.tabEl.classList.add('disconnected');
      tab.term.write('\r\n\x1b[1;31m[' + t("terminal.reconnect_failed") + ']\x1b[0m\r\n');
      return;
    }
    const delay = RECONNECT_DELAYS[tab.reconnects] || 3000;
    tab.reconnects++;
    await new Promise((r) => setTimeout(r, delay));
    if (tab.closed) return;
    try {
      const resp = await fetch(`/api/ssh/sessions/${sessionId}/snapshot`);
      if (resp.ok) {
        const snap = await resp.json();
        tab.term.clear();
        if (snap.output) tab.term.write(snap.output);
      }
    } catch (e) { /* 快照失败也继续重连 WS */ }
    if (!tab.closed) this._connectWS(sessionId);
  }

  /** 向当前终端发送文本（收藏命令用）：execute=true 时末尾加回车直接执行，
      否则只填入不执行。无活动会话或未连接时返回 false。 */
  sendText(text, execute = false) {
    if (!this.activeId) {
      showToast(t("terminal.need_session"));
      return false;
    }
    const tab = this.tabs.get(this.activeId);
    if (!tab || !tab.ws || tab.ws.readyState !== WebSocket.OPEN) {
      showToast(t("terminal.not_connected"));
      return false;
    }
    tab.ws.send(JSON.stringify({
      type: 'input', data: execute ? text + '\r' : text,
    }));
    tab.term.focus();
    return true;
  }

  // ----- 新建连接 -----
  async loadHosts() {
    try {
      const resp = await fetch('/api/hosts');
      if (!resp.ok) return;
      const data = await resp.json();
      this.hosts = Array.isArray(data) ? data : (data.hosts || []);
      const select = $('conn-host-select');
      select.innerHTML = `<option value="">${t("terminal.manual_input")}</option>`;
      for (const h of this.hosts) {
        const opt = document.createElement('option');
        opt.value = h.id;
        opt.textContent = `${h.name || h.host} (${h.host})`;
        select.appendChild(opt);
      }
      // 上下关联：已有实例直接下拉选，不手填 IP。
      try {
        const iresp = await fetch('/api/instances');
        if (iresp.ok) {
          const idata = await iresp.json();
          const list = (idata.instances || []).filter((i) => i.publicIp || i['public-ip']);
          if (list.length) {
            const group = document.createElement('optgroup');
            group.label = '已有实例';
            for (const inst of list) {
              const ip = inst.publicIp || inst['public-ip'];
              const opt = document.createElement('option');
              opt.value = 'inst:' + ip;
              opt.textContent = `${inst.displayName || inst['display-name'] || inst.id} (${ip})`;
              group.appendChild(opt);
            }
            select.appendChild(group);
          }
        }
      } catch (e) { /* 实例拉不到保留已保存主机/手动 */ }
    } catch (e) { /* /api/hosts 未就绪时只用手动输入 */ }
  }

  async createConnection(form) {
    const body = {};
    if (form.hostId) body.host_id = form.hostId;
    body.host = form.host;
    body.port = form.port;
    body.username = form.username;
    if (form.password) body.password = form.password;
    if (form.keyPath) body.key_path = form.keyPath;
    const resp = await fetch('/api/ssh/connect', {
      method: 'POST',
      headers: Object.assign({ 'Content-Type': 'application/json' }, await _csrfHeaders()),
      body: JSON.stringify(body),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      // The 409 host-key body carries {code, host, port, fingerprint}
      // (not `detail`): keep it on the error so the caller can offer
      // fingerprint confirmation and retry. 409 主机密钥错误的响应体
      // 是 {code, host, port, fingerprint}（没有 detail），挂在 Error
      // 上，调用方据此弹指纹确认、确认后重连。
      const err = new Error(data.detail || data.error || t("terminal.connect_failed"));
      err.data = data;
      err.status = resp.status;
      throw err;
    }
    this.openTab(data.session_id, `${data.username}@${data.host}`);
    return data;
  }

  // ----- 资源状态轮询（/api/system，每 5 秒） -----
  startStatsPolling() {
    this._refreshStats();
    this.statsTimer = setInterval(() => this._refreshStats(), STATS_INTERVAL_MS);
  }

  async _refreshStats() {
    const badge = $('sys-stats');
    if (!this.activeId) { badge.classList.add('hidden'); return; }
    try {
      const resp = await fetch('/api/system');
      if (!resp.ok) throw new Error('no stats');
      const s = await resp.json();
      // Compatible with two response formats: {cpu_percent, mem_percent, disk_percent} or {cpu: {percent}, memory: {...}, disk: {...}}. 兼容两种返回格式：{cpu_percent, mem_percent, disk_percent} 或 {cpu: {percent}, memory: {...}, disk: {...}}。
      const cpu = s.cpu_percent ?? s.cpu?.percent ?? s.cpu;
      const mem = s.mem_percent ?? s.memory?.percent ?? s.mem;
      const disk = s.disk_percent ?? s.disk?.percent ?? s.disk;
      $('stat-cpu').textContent = `CPU ${fmtPct(cpu)}`;
      $('stat-mem').textContent = `MEM ${fmtPct(mem)}`;
      $('stat-disk').textContent = `DISK ${fmtPct(disk)}`;
      badge.classList.remove('hidden');
    } catch (e) {
      badge.classList.add('hidden');  // Hide when /api/system is not ready, without erroring. /api/system 未就绪时隐藏，不报错。
    }
  }
}

function fmtPct(v) {
  if (v === undefined || v === null) return '--';
  if (typeof v === 'number') return `${v.toFixed(1)}%`;
  return String(v);
}

// ---------- SFTP file panel ----------
// Backend API, see web/sftp.py; paths are always validated by the backend (confined to the home directory). 后端接口见 web/sftp.py；路径一律由后端校验（限定在家目录内）。
const SFTP_MAX_EDIT = 1024 * 1024;  // Same as the backend MAX_EDIT_BYTES. 与后端 MAX_EDIT_BYTES 一致。
const CHUNKED_UPLOAD_THRESHOLD = 1024 * 1024;  // Files over 1 MB use chunked upload. 超过 1MB 的文件走分块上传。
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

class SFTPPanel {
  constructor(mgr) {
    this.mgr = mgr;
    this.currentPath = null;
    this.home = null;
    this.entries = [];
    this.editingPath = null;
    this._bindUI();
  }

  isOpen() { return $('sftp-panel').classList.contains('open'); }

  open() {
    if (!this.mgr.activeId) {
      showToast(t("terminal.need_session"));
      return;
    }
    $('sftp-panel').classList.add('open');
    this.load();
  }

  close() { $('sftp-panel').classList.remove('open'); }

  toggle() { this.isOpen() ? this.close() : this.open(); }

  /** 调 SFTP 接口：统一处理 {detail} / {ok:false, error} 两种错误信封。 */
  async _api(url, options = {}) {
    const method = (options.method || 'GET').toUpperCase();
    if (method !== 'GET' && method !== 'HEAD' && method !== 'OPTIONS') {
      const token = await MBot.csrfToken();
      if (token) options.headers = Object.assign({}, options.headers, { 'X-CSRF-Token': token });
    }
    const resp = await fetch(url, options);
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.detail || data.error || t("terminal.request_failed", {status: resp.status}));
    }
    return data;
  }

  _sessionLabel() {
    const tab = this.mgr.activeId && this.mgr.tabs.get(this.mgr.activeId);
    return tab ? tab.label : '';
  }

  async load(path) {
    const sid = this.mgr.activeId;
    if (!sid) {
      showToast(t("terminal.need_session"));
      this.close();
      return;
    }
    $('sftp-session').textContent = this._sessionLabel();
    const listEl = $('sftp-list');
    listEl.innerHTML = `<div class="sftp-empty">${t("terminal.loading")}</div>`;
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
        t("terminal.sftp_status", {count: this.entries.length, path: this.currentPath});
    } catch (err) {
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
    // The home directory is the root: it shows as "家目录" and each level below is clickable. 家目录为根：显示“家目录”，其下各级可点。
    const homeBtn = document.createElement('button');
    homeBtn.className = 'sftp-crumb';
    homeBtn.textContent = t("terminal.home_dir");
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
      div.textContent = t("terminal.empty_dir");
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
        (entry.is_symlink ? ' →' : '') + (entry.broken ? t("terminal.broken_link_suffix") : '');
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
        dl.textContent = t("terminal.sftp_download");
        dl.addEventListener('click', (e) => { e.stopPropagation(); this.download(fullPath); });
        actions.appendChild(dl);
      }
      if (!entry.outside_home) {
        const rn = document.createElement('button');
        rn.className = 'sftp-action';
        rn.textContent = t("terminal.sftp_rename");
        rn.addEventListener('click', (e) => { e.stopPropagation(); this.rename(entry.name); });
        actions.appendChild(rn);
      }
      const del = document.createElement('button');
      del.className = 'sftp-action sftp-action-danger';
      del.textContent = t("terminal.delete");
      del.addEventListener('click', (e) => { e.stopPropagation(); this.deleteEntry(entry); });
      actions.appendChild(del);
      row.appendChild(actions);

      if (entry.outside_home) {
        row.title = t("terminal.symlink_outside");
      } else if (entry.is_dir && !entry.broken) {
        row.title = t("terminal.dblclick_dir");
        row.addEventListener('dblclick', () => this.load(fullPath));
      } else if (!entry.is_dir && !entry.broken) {
        row.title = t("terminal.dblclick_file");
        row.addEventListener('dblclick', () => this.openFile(entry, fullPath));
      }
      listEl.appendChild(row);
    }
  }

  download(path) {
    const sid = this.mgr.activeId;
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
    const sid = this.mgr.activeId;
    if (!sid || !files.length) return;
    for (const file of files) {
      // Large files use chunked upload (with a progress bar, cancellable); small files use the original single upload. 大文件走分块上传（带进度条，可取消）；小文件走原单次上传。
      if (file.size > CHUNKED_UPLOAD_THRESHOLD) {
        await this._uploadChunked(sid, file);
      } else {
        $('sftp-status').textContent = t("terminal.uploading", {name: file.name});
        try {
          const form = new FormData();
          form.append('file', file);
          const url = `/api/ssh/sessions/${sid}/sftp/upload` +
            `?path=${encodeURIComponent(this.currentPath || '')}`;
          await this._api(url, { method: 'POST', body: form });
          showToast(t("terminal.uploaded", {name: file.name}));
        } catch (err) {
          showToast(t("terminal.upload_failed", {name: file.name, error: err.message}));
        }
      }
    }
    this.load(this.currentPath);
  }

  /** 分块上传（阶段 5 工作包 E）：init -> chunk 逐块 -> complete，
      进度条实时更新；点取消则发 cancel（带 confirm=true）删临时分块。 */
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
      $('sftp-status').textContent = t("terminal.uploading_pct", {name: file.name, pct: pct});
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
      showToast(t("terminal.uploaded", {name: file.name}));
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
        showToast(t("terminal.upload_cancelled", {name: file.name}));
      } else {
        showToast(t("terminal.upload_failed", {name: file.name, error: err.message}));
      }
    } finally {
      cancelBtn.removeEventListener('click', onCancel);
      progressEl.hidden = true;
      fillEl.style.width = '0%';
    }
  }

  async deleteEntry(entry) {
    const sid = this.mgr.activeId;
    if (!sid) return;
    const fullPath = sftpJoin(this.currentPath, entry.name);
    if (!window.confirm(t("terminal.delete_confirm", {name: entry.name}) +
        (entry.is_dir ? t("terminal.delete_dir_tip") : ''))) return;
    try {
      await this._api(
        `/api/ssh/sessions/${sid}/sftp?path=${encodeURIComponent(fullPath)}`,
        { method: 'DELETE' });
      showToast(t("terminal.deleted", {name: entry.name}));
      this.load(this.currentPath);
    } catch (err) {
      showToast(t("terminal.delete_failed", {error: err.message}));
    }
  }

  async rename(oldName) {
    const sid = this.mgr.activeId;
    if (!sid) return;
    const newName = window.prompt(t("terminal.rename_prompt"), oldName);
    if (!newName || newName === oldName) return;
    if (newName.includes('/') || newName === '.' || newName === '..') {
      showToast(t("terminal.rename_invalid"));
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
      showToast(t("terminal.renamed"));
      this.load(this.currentPath);
    } catch (err) {
      showToast(t("terminal.rename_failed", {error: err.message}));
    }
  }

  async mkdir() {
    const sid = this.mgr.activeId;
    if (!sid) return;
    const name = window.prompt(t("terminal.mkdir_prompt"));
    if (!name) return;
    try {
      await this._api(`/api/ssh/sessions/${sid}/sftp/mkdir`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: this.currentPath, name }),
      });
      showToast(t("terminal.mkdir_done", {name: name}));
      this.load(this.currentPath);
    } catch (err) {
      showToast(t("terminal.mkdir_failed", {error: err.message}));
    }
  }

  async openEditor(path) {
    const sid = this.mgr.activeId;
    if (!sid) return;
    try {
      const data = await this._api(
        `/api/ssh/sessions/${sid}/sftp/file?path=${encodeURIComponent(path)}`);
      this.editingPath = data.path;
      $('sftp-editor-title').textContent = t("terminal.edit_file", {path: data.path});
      $('sftp-editor-text').value = data.content;
      $('sftp-editor-error').classList.add('hidden');
      $('sftp-editor-modal').classList.remove('hidden');
      $('sftp-editor-text').focus();
    } catch (err) {
      showToast(t("terminal.open_failed", {error: err.message}));
    }
  }

  async saveEditor() {
    const sid = this.mgr.activeId;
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
      showToast(t("terminal.saved"));
      this.load(this.currentPath);
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove('hidden');
    }
  }

  _bindUI() {
    $('sftp-close').addEventListener('click', () => this.close());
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
    const panel = $('sftp-panel');
    panel.addEventListener('dragover', (e) => {
      e.preventDefault();
      panel.classList.add('sftp-dragover');
    });
    panel.addEventListener('dragleave', () => panel.classList.remove('sftp-dragover'));
    panel.addEventListener('drop', (e) => {
      e.preventDefault();
      panel.classList.remove('sftp-dragover');
      this.uploadFiles(e.dataTransfer.files);
    });
    $('sftp-editor-save').addEventListener('click', () => this.saveEditor());
  }
}

// ---------- Favorites panel ----------
// Backend API: GET/POST/DELETE /api/term-favorites. 后端接口：GET/POST/DELETE /api/term-favorites。
class FavoritesPanel {
  constructor(mgr) {
    this.mgr = mgr;
    this.items = [];
    this._bindUI();
  }

  isOpen() { return $('fav-panel').classList.contains('open'); }

  open() {
    $('fav-panel').classList.add('open');
    this.load();
  }

  close() { $('fav-panel').classList.remove('open'); }

  toggle() { this.isOpen() ? this.close() : this.open(); }

  async _api(url, options = {}) {
    const method = (options.method || 'GET').toUpperCase();
    if (method !== 'GET' && method !== 'HEAD' && method !== 'OPTIONS') {
      const token = await MBot.csrfToken();
      if (token) options.headers = Object.assign({}, options.headers, { 'X-CSRF-Token': token });
    }
    const resp = await fetch(url, options);
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.detail || data.error || t("terminal.request_failed", {status: resp.status}));
    }
    return data;
  }

  async load() {
    const listEl = $('fav-list');
    try {
      const data = await this._api('/api/term-favorites');
      this.items = data.items || [];
      this._render();
    } catch (err) {
      listEl.innerHTML = '<div class="sftp-empty sftp-error">' +
        t("terminal.load_failed", {error: err.message.replace(/</g, '&lt;')}) + '</div>';
    }
  }

  _render() {
    const listEl = $('fav-list');
    if (this.items.length === 0) {
      listEl.innerHTML = '<div class="sftp-empty">' + t("terminal.no_favorites") + '</div>';
      return;
    }
    listEl.innerHTML = '';
    for (const item of this.items) {
      const row = document.createElement('div');
      row.className = 'fav-item';
      const nameEl = document.createElement('div');
      nameEl.className = 'fav-item-name';
      nameEl.textContent = item.name;
      const cmdEl = document.createElement('div');
      cmdEl.className = 'fav-item-cmd';
      cmdEl.textContent = item.command;
      cmdEl.title = t("terminal.fav_fill_title");
      cmdEl.addEventListener('click', () => {
        if (this.mgr.sendText(item.command, false)) showToast(t("terminal.fav_filled", {name: item.name}));
      });
      const actions = document.createElement('div');
      actions.className = 'fav-item-actions';
      const runBtn = document.createElement('button');
      runBtn.className = 'sftp-action';
      runBtn.textContent = t("terminal.fav_run");
      runBtn.title = t("terminal.fav_run_title");
      runBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        this.mgr.sendText(item.command, true);
      });
      const delBtn = document.createElement('button');
      delBtn.className = 'sftp-action sftp-action-danger';
      delBtn.textContent = t("terminal.delete");
      delBtn.addEventListener('click', async (e) => {
        e.stopPropagation();
        if (!window.confirm(t("terminal.fav_delete_confirm", {name: item.name}))) return;
        try {
          await this._api(`/api/term-favorites/${encodeURIComponent(item.id)}`,
            { method: 'DELETE' });
          showToast(t("terminal.fav_deleted"));
          this.load();
        } catch (err) {
          showToast(t("terminal.delete_failed", {error: err.message}));
        }
      });
      actions.appendChild(runBtn);
      actions.appendChild(delBtn);
      row.appendChild(nameEl);
      row.appendChild(cmdEl);
      row.appendChild(actions);
      listEl.appendChild(row);
    }
  }

  async save() {
    const name = $('fav-name').value.trim();
    const command = $('fav-command').value.trim();
    if (!name || !command) {
      showToast(t("terminal.fav_empty"));
      return;
    }
    try {
      await this._api('/api/term-favorites', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, command }),
      });
      $('fav-name').value = '';
      $('fav-command').value = '';
      showToast(t("terminal.fav_saved"));
      this.load();
    } catch (err) {
      showToast(t("terminal.save_failed", {error: err.message}));
    }
  }

  _bindUI() {
    $('fav-close').addEventListener('click', () => this.close());
    $('fav-save').addEventListener('click', () => this.save());
  }
}

// ---------- Batch command execution ----------
// Backend API: POST /api/batch/exec, GET /api/batch/{id}, POST /api/batch/{id}/cancel. 后端接口：POST /api/batch/exec、GET /api/batch/{id}、POST /api/batch/{id}/cancel。
const BatchExec = {
  hosts: [],
  batchId: null,
  pollTimer: null,

  async _api(url, options = {}) {
    const method = (options.method || 'GET').toUpperCase();
    if (method !== 'GET' && method !== 'HEAD' && method !== 'OPTIONS') {
      const token = await MBot.csrfToken();
      if (token) options.headers = Object.assign({}, options.headers, { 'X-CSRF-Token': token });
    }
    const resp = await fetch(url, options);
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.detail || data.error || t("terminal.request_failed", {status: resp.status}));
    }
    return data;
  },

  async open() {
    $('batch-modal').classList.remove('hidden');
    $('batch-results').innerHTML = '';
    $('batch-cancel').hidden = true;
    this.batchId = null;
    const listEl = $('batch-host-list');
    listEl.innerHTML = `<div class="sftp-empty">${t("terminal.loading")}</div>`;
    try {
      const data = await this._api('/api/hosts');
      this.hosts = data.hosts || [];
      if (this.hosts.length === 0) {
        listEl.innerHTML = `<div class="sftp-empty">${t("terminal.no_saved_hosts")}</div>`;
        return;
      }
      listEl.innerHTML = '';
      for (const h of this.hosts) {
        const label = document.createElement('label');
        label.className = 'batch-host-item';
        const checkbox = document.createElement('input');
        checkbox.type = 'checkbox';
        checkbox.value = h.id;
        checkbox.className = 'batch-host-checkbox';
        const text = document.createElement('span');
        text.textContent = t("terminal.batch_host_label", {
          name: h.name || h.host, host: h.host,
          auth: h.auth_type === 'key' ? t("terminal.auth_key") : t("terminal.auth_password"),
        });
        label.appendChild(checkbox);
        label.appendChild(text);
        listEl.appendChild(label);
      }
    } catch (err) {
      listEl.innerHTML = '<div class="sftp-empty sftp-error">' +
        t("terminal.load_hosts_failed", {error: err.message.replace(/</g, '&lt;')}) + '</div>';
    }
  },

  _selectedHostIds() {
    return Array.from(document.querySelectorAll('.batch-host-checkbox:checked'))
      .map((el) => el.value);
  },

  async run() {
    const hostIds = this._selectedHostIds();
    const command = $('batch-command').value.trim();
    if (hostIds.length === 0) {
      showToast(t("terminal.batch_no_host"));
      return;
    }
    if (!command) {
      showToast(t("terminal.batch_empty_command"));
      return;
    }
    const names = hostIds.map((id) => {
      const h = this.hosts.find((x) => String(x.id) === id);
      return h ? (h.name || h.host) : id;
    }).join((I18n && I18n.getLang && I18n.getLang() === 'en') ? ', ' : '、');
    if (!window.confirm(t("terminal.batch_confirm", {names: names, command: command}))) return;
    try {
      const res = await this._api('/api/batch/exec', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ host_ids: hostIds, command, confirm: true }),
      });
      this.batchId = res.batchId;
      $('batch-cancel').hidden = false;
      $('batch-results').innerHTML = `<div class="sftp-empty">${t("terminal.batch_running")}</div>`;
      this._poll();
    } catch (err) {
      showToast(t("terminal.batch_failed", {error: err.message}));
    }
  },

  async cancel() {
    if (!this.batchId) return;
    if (!window.confirm(t("terminal.batch_cancel_confirm"))) return;
    try {
      await this._api(`/api/batch/${encodeURIComponent(this.batchId)}/cancel`,
        { method: 'POST' });
      showToast(t("terminal.batch_cancel_requested"));
    } catch (err) {
      showToast(t("terminal.batch_cancel_failed", {error: err.message}));
    }
  },

  _poll() {
    if (this.pollTimer) clearTimeout(this.pollTimer);
    if (!this.batchId) return;
    this._api(`/api/batch/${encodeURIComponent(this.batchId)}`).then((res) => {
      this._render(res.batch);
      if (res.batch && res.batch.status === 'running') {
        this.pollTimer = setTimeout(() => this._poll(), 1500);
      } else {
        $('batch-cancel').hidden = true;
      }
    }).catch(() => {
      this.pollTimer = setTimeout(() => this._poll(), 3000);
    });
  },

  _render(batch) {
    const el = $('batch-results');
    if (!batch) { el.innerHTML = ''; return; }
    const esc = (s) => String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    let html = `<div class="batch-status">${t("terminal.batch_status", {
      status: esc(batch.status),
      done: Object.keys(batch.results || {}).length,
      total: (batch.host_ids || []).length,
    })}</div>`;
    for (const hostId of (batch.host_ids || [])) {
      const r = (batch.results || {})[hostId];
      if (!r) {
        html += `<div class="batch-result"><b>${esc(hostId)}</b>: ${t("terminal.batch_waiting")}</div>`;
        continue;
      }
      html += `<div class="batch-result"><b>${esc(r.hostName || r.hostId)}</b> ` +
        `<span class="batch-result-status">${esc(r.status)}` +
        (r.exitCode != null ? t("terminal.batch_exit_code", {code: r.exitCode}) : '') + '</span>';
      if (r.error) html += `<pre class="batch-output batch-error">${esc(r.error)}</pre>`;
      if (r.stdout) html += `<pre class="batch-output">${esc(r.stdout)}</pre>`;
      if (r.stderr) html += `<pre class="batch-output batch-error">${esc(r.stderr)}</pre>`;
      html += '</div>';
    }
    el.innerHTML = html;
  },
};

// Module-level singleton: the TerminalManager notifies the panel to refresh when tabs are switched/closed. 模块级单例：TerminalManager 切标签/关标签时通知面板刷新。
let sftpPanel = null;
let favPanel = null;

// ---------- 实例卡片 SSH 一键直连 ----------
// Instance card SSH one-click login: POST /api/ssh/connect-instance auto-logs in as root (fixed password first, else the per-instance password saved at creation); on failure, fall back to the manual connect form (host prefilled when known). 实例卡片 SSH 一键直连：调 /api/ssh/connect-instance 自动登录 root（固定密码优先，没有时用开机时按实例存的那份）；失败回落手动连接表单（知道主机就预填）。
async function autoConnectInstance(mgr, { instanceId, profile, region, host }) {
  const attempt = async () => {
    const resp = await fetch('/api/ssh/connect-instance', {
      method: 'POST',
      headers: Object.assign({ 'Content-Type': 'application/json' }, await _csrfHeaders()),
      body: JSON.stringify({
        instance_id: instanceId, profile, region,
      }),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      const err = new Error(data.detail || data.error || t("terminal.direct_connect_failed"));
      err.data = data;
      err.status = resp.status;
      throw err;
    }
    return data;
  };
  try {
    const data = await attempt();
    mgr.openTab(data.session_id, `${data.username}@${data.host}`);
  } catch (err) {
    // Unknown/changed host key: show the fingerprint, confirm, retry once. 未知/变更的主机密钥：弹指纹确认，确认后重连一次。
    if (err.data && window.MBot && window.MBot.confirmHostKey && await window.MBot.confirmHostKey(err.data)) {
      try {
        const data = await attempt();
        mgr.openTab(data.session_id, `${data.username}@${data.host}`);
        return;
      } catch (err2) {
        err = err2;
      }
    }
    showToast(t("terminal.auto_login_failed", {error: err.message}));
    if (host) $('conn-host').value = host;
    // Public build default SSH port (DD / hardening script port). 公开版默认 SSH 端口（DD / 加固脚本改的端口）。
    if (!$('conn-port').value) $('conn-port').value = '16789';
    $('connect-error').classList.add('hidden');
    $('connect-modal').classList.remove('hidden');
    $('conn-password').focus();
  }
}

// ---------- 页面初始化 ----------
document.addEventListener('DOMContentLoaded', () => {
  const mgr = new TerminalManager();
  window.terminalManager = mgr;
  mgr.startStatsPolling();

  window.addEventListener('resize', () => {
    if (mgr.activeId) {
      const tab = mgr.tabs.get(mgr.activeId);
      if (tab) tab.fit.fit();
    }
  });

  const openConnectModal = () => {
    mgr.loadHosts();
    $('connect-error').classList.add('hidden');
    $('connect-modal').classList.remove('hidden');
    $('conn-host').focus();
  };
  $('btn-new-tab').addEventListener('click', openConnectModal);
  $('btn-empty-new').addEventListener('click', openConnectModal);
  document.querySelectorAll('[data-close]').forEach((btn) => {
    btn.addEventListener('click', () => $(btn.dataset.close).classList.add('hidden'));
  });

  // A saved host was selected -> auto-fill host/port/username. 选了已保存主机 -> 自动填 host/port/username。
  $('conn-host-select').addEventListener('change', (e) => {
    if (String(e.target.value).startsWith('inst:')) {
      $('conn-host').value = String(e.target.value).slice(5);
      $('conn-username').value = 'root';
      return;
    }
    const host = mgr.hosts.find((h) => String(h.id) === e.target.value);
    if (!host) return;
    $('conn-host').value = host.host || '';
    $('conn-port').value = host.port || 22;
    $('conn-username').value = host.username || 'root';
    if (host.key_path) $('conn-key-path').value = host.key_path;
  });

  $('connect-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const errEl = $('connect-error');
    errEl.classList.add('hidden');
    const form = {
      hostId: ($('conn-host-select').value && !$('conn-host-select').value.startsWith('inst:')) ? $('conn-host-select').value : null,
      host: $('conn-host').value.trim(),
      port: parseInt($('conn-port').value, 10) || 22,
      username: $('conn-username').value.trim(),
      password: $('conn-password').value || null,
      keyPath: $('conn-key-path').value.trim() || null,
    };
    const finish = () => {
      $('connect-modal').classList.add('hidden');
      $('conn-password').value = '';  // Passwords are never left in the form. 密码不留在表单里。
    };
    try {
      await mgr.createConnection(form);
      finish();
    } catch (err) {
      // Unknown/changed host key: show the fingerprint, confirm, retry once. 未知/变更的主机密钥：弹指纹确认，确认后重连一次。
      if (err.data && window.MBot && window.MBot.confirmHostKey && await window.MBot.confirmHostKey(err.data)) {
        try {
          await mgr.createConnection(form);
          finish();
          return;
        } catch (err2) {
          errEl.textContent = err2.message;
          errEl.classList.remove('hidden');
          return;
        }
      }
      errEl.textContent = err.message;
      errEl.classList.remove('hidden');
    }
  });

  // ---------- SFTP file panel: slides out from the right ----------
  sftpPanel = new SFTPPanel(mgr);
  window.sftpPanel = sftpPanel;
  $('btn-sftp').addEventListener('click', () => sftpPanel.toggle());

  // ---------- Favorites panel: slides out from the left ----------
  favPanel = new FavoritesPanel(mgr);
  window.favPanel = favPanel;
  $('btn-favorites').addEventListener('click', () => favPanel.toggle());

  // ---------- Batch command execution ----------
  $('btn-batch').addEventListener('click', () => BatchExec.open());
  $('batch-run').addEventListener('click', () => BatchExec.run());
  $('batch-cancel').addEventListener('click', () => BatchExec.cancel());

  $('btn-fullscreen').addEventListener('click', () => {
    $('terminal-page').classList.toggle('fullscreen');
    if (mgr.activeId) {
      const tab = mgr.tabs.get(mgr.activeId);
      if (tab) setTimeout(() => tab.fit.fit(), 50);
    }
  });

  $('btn-close-tab').addEventListener('click', async () => {
    // Close this SSH window: close the current session (if any), then
    // leave the terminal page — back to where we came from, or the
    // instance list when the page was opened directly (no history).
    // 关闭此 SSH 窗口：先关当前会话（如果有），再离开终端页——回到来处；
    // 直接打开的页面没有上一页，回实例列表。
    if (mgr.activeId) await mgr.closeTab(mgr.activeId);
    if (history.length > 1) history.back();
    else location.href = '/instances';
  });

  // Instance card SSH one-click login: /terminal?instance=<id>&profile=&region=&host=
  // 实例卡片 SSH 一键直连：带 instance 参数打开时自动调后端直连，成功直接开标签；失败回落到手动连接表单（预填主机）。
  const _params = new URLSearchParams(location.search);
  const _instanceId = _params.get('instance');
  if (_instanceId) {
    autoConnectInstance(mgr, {
      instanceId: _instanceId,
      profile: _params.get('profile') || null,
      region: _params.get('region') || null,
      host: _params.get('host') || null,
    });
  }
  // Serial console direct connect: /terminal?session=<id>&label=...
  // (the session was already created by POST /api/ssh/connect-console,
  // so just open its tab). 串行控制台直连：会话已由后端建好，直接开标签。
  // Pass console: true so the tab pokes getty once on connect and the
  // login prompt shows without the user pressing Enter first.
  const _sessionId = _params.get('session');
  if (_sessionId) {
    // Pass the instance OCID (from ?console_instance=, set by the console
    // direct-connect button) so the tab can auto-login with the saved
    // boot root password. 把实例 OCID（?console_instance=，控制台直连
    // 按钮带的）传进去，让标签能用保存的开机 root 密码自动登录。
    mgr.openTab(_sessionId, _params.get('label') || t("terminal.serial_console"), { console: true, instanceId: _params.get('console_instance') || null });
  }
});
