
const $ = (id) => document.getElementById(id);
let lastState = null;
let reportDays = 0;
let diagDone = false;

async function api(url, options){
  const res = await fetch(url, Object.assign({credentials:'include'}, options||{}));
  if(!res.ok){ let t = await res.text(); throw new Error(t.slice(0,200)||res.status); }
  const ct = res.headers.get('content-type')||'';
  return ct.includes('json') ? res.json() : res;
}
const icons = {
  overview:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  logs:'M5 3h14v18H5z M9 8h6 M9 12h6 M9 16h4',
  report:'M3 3v18h18 M8 16v-5 M13 16V5 M18 16V9',
  commands:'M12 6Q8 3 2 5v14q6-2 10 1 4-3 10-1V5q-6-2-10 1v14',
  bench:'M3 4h18v16H3z M7 9l3 3-3 3 M13 15h4',
  settings:'M3 7h4m4 0h10M3 17h10m4 0h4 M7 7a2 2 0 1 0 4 0 2 2 0 1 0-4 0 M13 17a2 2 0 1 0 4 0 2 2 0 1 0-4 0',
  updates:'M12 3v12 M7 10l5 5 5-5 M4 17v4h16v-4',
  diag:'M2 12h5l3-8 4 16 3-8h5'
};
const tabs = [...document.querySelectorAll('nav button')];
function go(tab){ tabs.find(b=>b.dataset.tab===tab)?.click(); }
tabs.forEach(btn=>{
  btn.insertAdjacentHTML('afterbegin',`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="${icons[btn.dataset.tab]}"/></svg>`);
  btn.onclick = ()=>{
    tabs.forEach(b=>{b.classList.toggle('on',b===btn); if(b===btn) b.setAttribute('aria-current','page'); else b.removeAttribute('aria-current');});
    $('page-title').textContent=btn.textContent;
    window.scrollTo(0,0);
    if(location.protocol!=='file:') history.replaceState(null,'','#'+btn.dataset.tab);
    document.querySelectorAll('.panel').forEach(p=>p.classList.toggle('on', p.id==='tab-'+btn.dataset.tab));
    if(btn.dataset.tab==='logs') loadLogs();
    if(btn.dataset.tab==='settings') loadSettings();
    if(btn.dataset.tab==='commands' && !cmdLoaded) loadCommands();
    if(btn.dataset.tab==='report' && !reportDays) loadReport(1);
    if(btn.dataset.tab==='diag' && !diagDone) runDiag();
  };
});

function esc(s){ return (s==null?'':String(s)).replace(/[&<>]/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c])); }
function mdLite(s){ return esc(s).replace(/[*][*](.+?)[*][*]/g, '<b>$1</b>'); }
function fmtMin(m){ m=Math.round(m||0); if(m<60) return m+' 分钟'; const h=Math.floor(m/60), r=m%60; return r? `${h} 小时 ${r} 分` : `${h} 小时`; }

async function refresh(){
  try{
    const s = await api('/api/state');
    lastState = s;
    const host = s.host;
    $('dot-host').className = 'dot ' + (host.alive?'ok':'bad');
    $('host-text').textContent = host.alive ? '宿主运行中' : '宿主未运行';
    $('dot-qq').className = 'dot ' + (s.qq.connected?'ok':(s.qq.mode==='error'?'bad':'warn'));
    const qqLabel = s.qq.mode==='botpy' ? (s.qq.connected?'QQ 已连接':'QQ 连接中')
      : s.qq.mode==='mock' ? 'QQ mock 模式' : s.qq.mode==='error' ? 'QQ 异常' : 'QQ 待宿主启动';
    $('qq-text').textContent = qqLabel;
    $('dot-src').className = 'dot ' + (s.health.warning?'warn':'ok');
    $('src-text').textContent = s.health.warning ? '有数据源异常' : '数据源正常';
    $('healthbar').innerHTML = s.health.warning ? `<div class="warnbar">${esc(s.health.warning)}</div>` : '';
    $('sync').textContent = '更新于 '+new Date().toLocaleTimeString('zh-CN',{hour12:false});
    $('c-events').textContent = s.today.events ?? '—';
    $('c-fish').textContent = s.stats?.ok ? s.stats.catches.toLocaleString()+' 条' : '—';
    $('fish-note').textContent = s.stats?.ok ? `金 ${s.stats.gold}  ·  紫 ${s.stats.purple}` : (s.stats?.detail || '暂无账本数据');
    const phaseLabel = s.task.running ? '运行中' : !host.alive ? '宿主未启动' : ({idle:'空闲',preparing:'准备中',paused:'已暂停',stopping:'正在停止'})[s.task.phase] || '状态待确认';
    $('c-task').textContent = s.task.label || phaseLabel;
    $('c-task-note').textContent = s.task.running && s.task.last_message || phaseLabel;
    if (s.task.phase === 'unknown') $('c-task-note').textContent = s.task.reason || phaseLabel;
    $('control-start').disabled = !host.alive || s.task.phase !== 'idle';
    $('control-stop').disabled = !s.task.running || !s.task.stop_hotkey_enabled;
    $('control-start').title = $('control-start').disabled ? '仅在宿主已启动且自动流空闲时可用' : '';
    $('control-stop').title = !s.task.stop_hotkey_enabled ? '请先在运行控制启用停止快捷键' : (!s.task.running ? '仅在确认任务运行时可用' : '');
    $('c-elapsed').textContent = s.task.has_detail ? fmtMin(s.task.elapsed_minutes) : '—';
    $('c-limit').textContent = s.task.running
      ? '仅汇报实际运行时长'
      : phaseLabel;
    $('c-today').textContent = `${s.today.sessions} 个任务`;
    $('c-today-note').textContent = fmtMin(s.today.minutes)+(s.today.success_rate==null ? '' : ' · 成功率 '+s.today.success_rate+'%');
    const kv = [['宿主进程',host.pids.length ? 'PID '+host.pids.join(', ') : '等待启动'], ['任务状态', phaseLabel]];
    if(s.task.has_detail){
      kv.push(['任务', s.task.label]);
      kv.push(['开始时间', s.task.started_at]);
      kv.push(['最近事件', s.task.last_message]);
      if(s.task.progress_catches!=null) kv.push(['本轮新增渔获', s.task.progress_catches+' 条']);
    }
    kv.push(['消息通道',qqLabel]);
    $('session-kv').innerHTML = kv.map(([k,v])=>`<div class="k">${esc(k)}</div><div>${esc(v)}</div>`).join('') || '<div class="empty">暂无</div>';
    renderEvents(s.recent_events, $('recent-events'));
    renderAlerts(s.alerts);
  }catch(e){
    $('sync').textContent='更新失败';
    $('healthbar').innerHTML='<div class="warnbar">暂时无法同步，页面可能显示上次的数据。正在自动重试。</div>';
    for(const id of ['host','qq','src']) $('dot-'+id).className='dot';
  }
}

function renderEvents(events, target){
  if(!events || !events.length){ target.innerHTML = '<div class="empty">暂无事件</div>'; return; }
  const rows = events.map(e=>{
    const tag = e.severity==='critical' ? '<span class="tag bad">异常</span>' : e.severity==='warn' ? '<span class="tag warn">警告</span>' : '<span class="tag">信息</span>';
    return `<tr><td class="mono" style="white-space:nowrap">${esc(e.time)}</td><td>${tag}</td><td>${esc(e.action)}</td><td>${esc(e.message)}</td></tr>`;
  }).join('');
  target.innerHTML = `<table><thead><tr><th>时间</th><th>级别</th><th>任务</th><th>内容</th></tr></thead><tbody>${rows}</tbody></table>`;
}

function renderAlerts(alerts){
  if(!alerts || !alerts.length){ $('alerts').innerHTML = '<div class="empty">暂无告警</div>'; return; }
  const kinds = {status_start:'任务开始',status_periodic:'间隔通知',daily:'日报',stopped:'异常停止',completion:'完成',radiant:'焕彩',host_exit:'宿主退出',silent:'静默任务',session_paused:'任务暂停',session_resumed:'任务恢复',run_failed:'上轮失败'};
  const rows = alerts.slice(0,8).map(a=>`<tr><td class="mono" style="white-space:nowrap">${esc(a.at)}<br>${esc(kinds[a.kind] || a.kind)}</td><td><span class="tag ${a.sent?'ok':a.status==='发送失败'?'bad':''}">${esc(a.api_accepted===true?'QQ 接口已接受':a.status)}</span><div class="hint">${a.api_accepted!==null && a.api_accepted!==undefined ? (a.device_received===true?'设备已收件':'设备收件未确认')+'<br>':''}${esc(a.detail)}</div></td><td style="white-space:pre-wrap">${esc(a.text)}</td></tr>`).join('');
  $('alerts').innerHTML = `<table><thead><tr><th>时间</th><th>状态</th><th>内容</th></tr></thead><tbody>${rows}</tbody></table>`;
}

async function controlTask(action){
  const button = $('control-'+action), note = $('control-note');
  if(button.disabled) return;
  button.disabled = true; note.textContent = action==='start' ? '校验空闲状态并发送快捷键…' : '校验运行状态并发送快捷键…';
  try{
    const result = await api('/api/control/'+action, {method:'POST'});
    note.textContent = result.detail;
    await refresh();
  }catch(e){ note.textContent = '控制失败：'+e.message; }
  finally { await refresh(); }
}

async function loadLogs(){
  const params = new URLSearchParams();
  const kw = $('log-keyword').value.trim(); if(kw) params.set('keyword', kw);
  const sev = $('log-severity').value; if(sev) params.set('severity', sev);
  params.set('limit', $('log-limit').value || 120);
  try{
    const data = await api('/api/events?'+params.toString());
    renderEvents(data.events, $('log-table'));
  }catch(e){ $('log-table').innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
}

async function loadTail(){
  const out = $('tail-out'); out.style.display='block'; out.textContent='读取中（仅尾部 2MB）…';
  try{
    const data = await api('/api/logs/tail?lines=80');
    out.textContent = data.lines.length ? data.lines.join('\n') : '未找到可读的 maafw.log';
  }catch(e){ out.textContent = e.message; }
}

async function loadReport(days){
  reportDays = days;
  $('report-text').textContent = '生成中…'; $('report-note').textContent = '';
  try{
    const data = await api('/api/report?days='+days);
    $('report-text').innerHTML = `<pre style="background:#fff;color:var(--text);padding:0;font-family:inherit;white-space:pre-wrap">${mdLite(data.text)}</pre>`;
    $('report-note').textContent = '生成于 '+data.computed_at;
  }catch(e){ $('report-text').textContent = e.message; }
}

async function loadFishing(mode){
  $('fishing-text').textContent = '生成中…';
  try{
    const data = await api('/api/fishing?mode='+mode);
    $('fishing-text').innerHTML = `<pre style="background:#fff;color:var(--text);padding:0;font-family:inherit;white-space:pre-wrap">${mdLite(data.text)}</pre>`;
    const img = $('fishing-img');
    if(!data.active){ img.style.display='none'; }
    else { img.src = '/api/fishing.png?mode='+mode+'&t='+Date.now(); img.style.display='block'; }
  }catch(e){ $('fishing-text').textContent = e.message; }
}

async function runBench(){
  const text = $('bench-input').value.trim(); if(!text) return;
  try{
    const data = await api('/api/testbench', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({text})});
    const r = data.route;
    $('bench-result').innerHTML = `<div class="kv">
      <div class="k">命中指令</div><div><b>${esc(r.intent)}</b> · 置信度 ${r.confidence} · 匹配「${esc(r.matched||'-')}」</div>
      <div class="k">参数</div><div>${esc(r.arg||'—')}</div>
    </div><div class="hr"></div><pre style="background:#fff;color:var(--text);padding:0;font-family:inherit;white-space:pre-wrap">${mdLite(data.reply)}</pre>`;
  }catch(e){ $('bench-result').textContent = e.message; }
}

let cmdLoaded = false;
async function loadCommands(){
  const box = $('cmd-table');
  try{
    const data = await api('/api/commands');
    const rows = data.commands.map(c=>`<tr>
      <td class="mono" style="white-space:nowrap"><b>${esc(c.cmd)}</b></td>
      <td>${esc(c.desc)}</td>
      <td class="hint" style="font-size:12px">${esc((c.aliases||[]).join(' / '))}</td>
    </tr>`).join('');
    box.innerHTML = `<table><thead><tr><th style="width:110px">指令</th><th>作用</th><th style="width:38%">也可以这样说</th></tr></thead><tbody>${rows}</tbody></table>`;
    cmdLoaded = true;
  }catch(e){ box.innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
}

function recordStartHotkey(e){
  if(!/^F([1-9]|1[0-2])$/.test(e.key)) return;
  e.preventDefault();
  if(e.metaKey || ['F5','F12'].includes(e.key)){ $('settings-msg').textContent='不支持此快捷键'; return; }
  e.target.value = [e.ctrlKey?'Ctrl':'',e.altKey?'Alt':'',e.shiftKey?'Shift':'',e.key].filter(Boolean).join('+');
}
function syncOptions(){
  $('s-stop-enabled').disabled = !$('s-stop-master').checked;
  $('s-quiet-start').disabled = $('s-quiet-end').disabled = !$('s-quiet-enabled').checked;
  $('s-status-shot').disabled = !$('s-shot').checked;
}
async function loadSettings(){
  try{
    const s = await api('/api/settings');
    $('s-quiet-enabled').checked = s.quiet_enabled;
    $('s-stop-master').checked = s.stop_hotkey_enabled;
    $('s-shot').onchange = syncOptions;
    $('s-report-time').value = s.report_time; $('s-quiet-start').value = s.quiet_start; $('s-quiet-end').value = s.quiet_end;
    $('s-dedupe').value = s.dedupe_minutes; $('s-silent').value = s.silent_minutes;
    $('s-task-stopped').checked = s.task_stopped; $('s-host-exit').checked = s.host_exit;
    $('s-silent-on').checked = s.silent_task;
    $('s-daily').checked = s.daily_report; $('s-completion').checked = s.notify_completion;
    $('s-periodic').checked = s.periodic_enabled; $('s-periodic-start').checked = s.periodic_on_start;
    $('s-periodic-min').value = s.periodic_minutes;
    $('s-status-shot').checked = s.status_screenshot;
    $('s-radiant').checked = s.radiant_use_host_screenshot === true;
    $('s-rad-wait').value = s.radiant_screenshot_wait_ms;
    $('s-rad-dir').value = s.radiant_screenshot_dir;
    $('s-no-catch').checked = s.no_catch === true;
    $('s-stop-enabled').checked = s.remote_stop_enabled === true;
    $('s-stop-hotkey').value = s.remote_stop_hotkey || 'F11';
    $('s-start-enabled').checked = s.remote_start_enabled === true;
    $('s-start-hotkey').value = s.remote_start_hotkey || 'Ctrl+Alt+F10';
    $('s-shot').checked = s.screenshot_enabled; $('s-autostart').checked = s.autostart;
    $('s-tray-mode').value = !s.tray_enabled ? 'off' : (s.tray_follow_host ? 'follow' : 'always');
    $('s-shot-interval').value = s.screenshot_min_interval_sec; $('s-shot-cache').value = s.screenshot_cache_sec;
    $('s-retention').value = s.log_retention_days;
    syncOptions();
    $('wl-list').innerHTML = (s.whitelist.length ? s.whitelist.map(w=>`<div class="row" style="justify-content:space-between;border-bottom:1px solid #f1f2f5;padding:6px 0"><span class="mono">${esc(w)}</span><button class="act ghost" onclick="removeWhitelist('${esc(w)}')">移除</button></div>`).join('') : '<div class="empty">白名单为空：机器人不会回复任何人</div>');
    const p = s.pending_openids || [];
    $('pending-openids').innerHTML = p.length ? p.map(o=>`<div class="row" style="justify-content:space-between;border-bottom:1px solid #f1f2f5;padding:6px 0"><span class="mono">${esc(o)}</span><button class="act" onclick="approveOpenid('${esc(o)}')">加入白名单</button></div>`).join('') : '<div class="empty">暂无</div>';
  }catch(e){ $('settings-msg').textContent = e.message; }
}

async function saveSettings(){
  const payload = {
    radiant_use_host_screenshot: $('s-radiant').checked,
    radiant_screenshot_wait_ms: +$('s-rad-wait').value,
    radiant_screenshot_dir: $('s-rad-dir').value.trim(),
    no_catch: $('s-no-catch').checked,
    quiet_enabled: $('s-quiet-enabled').checked,
    stop_hotkey_enabled: $('s-stop-master').checked,
    remote_stop_enabled: $('s-stop-enabled').checked,
    remote_stop_hotkey: $('s-stop-hotkey').value.trim(),
    remote_start_enabled: $('s-start-enabled').checked,
    remote_start_hotkey: $('s-start-hotkey').value.trim(),
    report_time: $('s-report-time').value.trim(), quiet_start: $('s-quiet-start').value.trim(), quiet_end: $('s-quiet-end').value.trim(),
    dedupe_minutes: +$('s-dedupe').value, silent_minutes: +$('s-silent').value,
    task_stopped: $('s-task-stopped').checked, host_exit: $('s-host-exit').checked,
    silent_task: $('s-silent-on').checked,
    daily_report: $('s-daily').checked, notify_completion: $('s-completion').checked,
    periodic_enabled: $('s-periodic').checked, periodic_on_start: $('s-periodic-start').checked,
    periodic_minutes: +$('s-periodic-min').value, status_screenshot: $('s-status-shot').checked,
    screenshot_enabled: $('s-shot').checked, autostart: $('s-autostart').checked,
    tray_enabled: $('s-tray-mode').value !== 'off',
    tray_follow_host: $('s-tray-mode').value === 'follow',
    screenshot_min_interval_sec: +$('s-shot-interval').value, screenshot_cache_sec: +$('s-shot-cache').value,
    log_retention_days: +$('s-retention').value
  };
  try{
    await api('/api/settings', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)});
    await loadSettings();
    await refresh();
    $('settings-msg').textContent = '已保存 · '+new Date().toLocaleTimeString();
  }catch(e){ $('settings-msg').textContent = '保存失败：'+e.message; }
}

async function addWhitelist(){
  const entry = $('wl-input').value.trim(); if(!entry) return;
  await api('/api/whitelist', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({entry})});
  $('wl-input').value=''; loadSettings();
}
async function removeWhitelist(entry){
  await api('/api/whitelist?entry='+encodeURIComponent(entry), {method:'DELETE'});
  loadSettings();
}
async function approveOpenid(openid){
  await api('/api/whitelist', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({entry:'openid:'+openid})});
  loadSettings();
}

async function runDiag(){
  diagDone = true;
  $('diag-note').textContent = '检查中…';
  try{
    const d = await api('/api/diag');
    const rows = d.sources.map(s=>`<tr><td>${esc(s.label)}</td><td>${s.ok?'<span class="tag ok">正常</span>':'<span class="tag bad">异常</span>'}</td><td>${esc(s.detail)}</td><td class="mono" style="font-size:11.5px">${esc(s.path)}</td></tr>`).join('');
    $('diag-result').innerHTML = `<table><thead><tr><th>数据源</th><th>状态</th><th>说明</th><th>路径</th></tr></thead><tbody>${rows}</tbody></table>
      <div class="hr"></div><div class="kv">
      <div class="k">宿主路径</div><div class="mono">${esc(d.host_path)}</div>
      <div class="k">QQ 模式</div><div>${esc(d.qq.mode)} · ${d.qq.connected?'已连接':'未连接'}</div>
      <div class="k">每日推送</div><div>${esc(d.daily)}</div><div class="k">常驻辅助</div><div>${esc(d.harvest)}</div>
      <div class="k">Python</div><div>${esc(d.python)}</div>
      <div class="k">版本</div><div>${esc(d.version)}</div>
      </div>`;
    $('diag-note').textContent = '完成';
  }catch(e){ $('diag-note').textContent = e.message; }
}

async function loadShot(){
  $('shot-note').textContent = '抓取中…';
  try{
    const res = await fetch('/api/shot', {credentials:'include'});
    const ct = res.headers.get('content-type')||'';
    if(ct.includes('image')){
      const blob = await res.blob(); $('shot-img').src = URL.createObjectURL(blob); $('shot-img').style.display='block';
      $('shot-note').textContent = ['window','screen'].includes(res.headers.get('x-shot-source')) ? '实时画面' : '失败现场（非实时）';
    } else {
      const data = await res.json(); $('shot-note').textContent = data.caption || '取不到画面';
    }
  }catch(e){ $('shot-note').textContent = e.message; }
}

async function testAlert(){
  try{ const r = await api('/api/alerts/test', {method:'POST'}); $('alert-msg').textContent = r.detail; }
  catch(e){ $('alert-msg').textContent = e.message; }
}

async function loadReleaseHistory(){
  const box = $('release-history');
  try {
    const data = await api('/api/updates');
    const channel = $('update-channel');
    channel.value = channel.dataset.saved = data.channel;
    channel.disabled = false;
    box.replaceChildren();
    for(const item of data.history){
      const entry = document.createElement('details');
      const title = document.createElement('summary');
      const notes = document.createElement('div');
      entry.open = item.version === data.current;
      entry.style.cssText = 'padding:14px 0;border-top:1px solid var(--line)';
      title.style.cssText = 'cursor:pointer;font-weight:600';
      title.textContent = (entry.open ? '当前版本 · ' : '') + item.title;
      notes.style.cssText = 'white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.85;margin-top:10px';
      notes.textContent = item.notes;
      entry.append(title,notes);
      box.append(entry);
    }
    if(!data.history.length) box.textContent = '未找到随包更新日志';
  } catch { box.textContent = '读取本机日志失败，请刷新控制台。'; }
}
let updateSeq = 0;
async function saveChannel(){
  const field = $('update-channel');
  field.disabled = true;
  ++updateSeq;
  $('update-check').disabled = true;
  $('channel-status').textContent = '保存中…';
  try {
    const saved = await api('/api/updates/channel',{method:'POST', headers:{'Content-Type':'application/json'},body:JSON.stringify({channel:field.value})});
    field.dataset.saved = saved.channel;
    $('channel-status').textContent = '已保存';
  } catch {
    field.value = field.dataset.saved;
    $('channel-status').textContent = '保存失败，请重试';
  } finally {
    field.disabled = false;
    $('update-check').disabled = false;
    checkUpdates(true);
  }
}
async function checkUpdates(force=false){
  const button = $('update-check'), state = $('update-state'), field = $('update-channel');
  if(button.disabled) return;
  const seq = ++updateSeq;
  button.disabled = true;
  state.textContent = '正在检查 GitHub Releases…';
  $('update-dot').hidden = true;
  $('remote-title').textContent = '渠道最新版本 · 更新日志';
  $('remote-notes').textContent = '';
  $('release-link').href = 'https://github.com/Aholefish/maapetit-qqbot/releases';
  $('release-link').textContent = '查看 GitHub 发布页';
  try {
    const result = await api('/api/updates/check?force='+force,{method:'POST'});
    if(seq !== updateSeq) return;
    field.value = field.dataset.saved = result.channel;
    field.disabled = false;
    state.textContent = result.message + ' · 检查时间 ' + result.checked;
    if(result.error || !result.latest){
      $('remote-notes').textContent = result.error ? '暂时无法获取发布说明，可查看下方本机日志。' : '该渠道暂无发布记录。';
      return;
    }
    $('update-dot').hidden = !result.available;
    $('release-link').href = result.url;
    if(result.available) $('release-link').textContent = '前往 GitHub 下载安装包';
    $('remote-title').textContent = '渠道最新版本 ' + result.latest + ' · 更新日志';
    $('remote-notes').textContent = result.notes || '该版本未填写发布说明。';
  } catch { if(seq === updateSeq) state.textContent = '检测失败，请稍后重试。'; }
  finally { if(seq === updateSeq) button.disabled = false; }
}
loadReleaseHistory().then(()=>checkUpdates());
setInterval(()=>checkUpdates(), 6*60*60*1000);
refresh(); setInterval(refresh, 3000);
const initialTab = location.hash.replace('#','');
if(initialTab) go(initialTab);
for(const [id,run] of [['log-keyword',loadLogs],['bench-input',runBench]]){
  $(id).addEventListener('keydown',e=>{if(e.key==='Enter' && !e.isComposing) run();});
}
