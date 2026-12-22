"""控制台页面：单页原生 HTML/JS，无前端构建链（PRD §13）。"""

from __future__ import annotations

BASE_CSS = """
:root{
  --bg:#f6f7f9; --card:#ffffff; --text:#1f2430; --muted:#8892a0; --line:#e6e8ec;
  --accent:#3b82f6; --accent-soft:#eaf2ff; --ok:#18a058; --warn:#f0a020; --bad:#d03050;
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);
  font:14px/1.55 -apple-system,"Segoe UI","Microsoft YaHei",system-ui,sans-serif}
a{color:var(--accent);text-decoration:none}
.wrap{max-width:1080px;margin:0 auto;padding:20px 20px 60px}
header{display:flex;align-items:center;gap:14px;flex-wrap:wrap;margin-bottom:16px}
h1{font-size:19px;margin:0;font-weight:650;letter-spacing:.2px}
h2{font-size:15px;margin:0 0 10px;font-weight:650}
.sub{color:var(--muted);font-size:12.5px}
.pill{display:inline-flex;align-items:center;gap:6px;background:#fff;border:1px solid var(--line);
  border-radius:999px;padding:4px 11px;font-size:12.5px;color:#4b5565}
.dot{width:7px;height:7px;border-radius:50%;background:var(--muted)}
.dot.ok{background:var(--ok)} .dot.bad{background:var(--bad)} .dot.warn{background:var(--warn)}
nav{display:flex;gap:4px;flex-wrap:wrap;margin-bottom:16px;border-bottom:1px solid var(--line)}
nav button{background:none;border:none;padding:9px 14px;font-size:13.5px;color:#5b6472;cursor:pointer;
  border-bottom:2px solid transparent;font-family:inherit}
nav button.on{color:var(--accent);border-bottom-color:var(--accent);font-weight:600}
.panel{display:none} .panel.on{display:block}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:15px 16px}
.card .k{font-size:12px;color:var(--muted);margin-bottom:6px}
.card .v{font-size:20px;font-weight:650;letter-spacing:.2px}
.card .v.small{font-size:15px}
.card .note{font-size:12px;color:var(--muted);margin-top:6px}
.row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
button.act{background:var(--accent);color:#fff;border:none;border-radius:8px;padding:8px 14px;
  font-size:13px;cursor:pointer;font-family:inherit}
button.act.ghost{background:#fff;color:var(--text);border:1px solid var(--line)}
button.act:disabled{opacity:.55;cursor:not-allowed}
input,select,textarea{font:inherit;color:inherit;background:#fff;border:1px solid var(--line);
  border-radius:8px;padding:8px 10px;outline:none}
input:focus,textarea:focus,select:focus{border-color:var(--accent)}
textarea{width:100%;min-height:120px;resize:vertical;line-height:1.6}
label.field{display:flex;flex-direction:column;gap:6px;font-size:13px;margin-bottom:12px}
label.inline{display:flex;align-items:center;gap:8px;font-size:13px;margin:6px 0}
table{width:100%;border-collapse:collapse;font-size:12.8px}
th{text-align:left;color:var(--muted);font-weight:500;padding:8px 10px;border-bottom:1px solid var(--line);white-space:nowrap}
td{padding:8px 10px;border-bottom:1px solid #f1f2f5;vertical-align:top}
tr:last-child td{border-bottom:none}
.tag{display:inline-block;padding:1px 7px;border-radius:6px;font-size:11.5px;background:#f1f3f6;color:#59616e}
.tag.bad{background:#fdecef;color:var(--bad)} .tag.warn{background:#fff6e6;color:#a86b00}
.tag.ok{background:#e9f7ef;color:var(--ok)}
pre{background:#0f1420;color:#d7e0ee;padding:12px;border-radius:10px;overflow:auto;font-size:12px;
  line-height:1.6;font-family:Consolas,Menlo,monospace;margin:0}
.mono{font-family:Consolas,Menlo,monospace}
.hint{color:var(--muted);font-size:12.5px}
.empty{color:var(--muted);padding:22px;text-align:center;font-size:13px}
.section{margin-bottom:16px}
.hr{height:1px;background:var(--line);margin:14px 0}
.warnbar{background:#fff7e8;border:1px solid #ffe3b3;color:#8a5a00;border-radius:10px;
  padding:10px 14px;font-size:13px;margin-bottom:14px}
img.shot{max-width:100%;border-radius:10px;border:1px solid var(--line);background:#fff}
.kv{display:grid;grid-template-columns:130px 1fr;gap:6px 12px;font-size:13px}
.kv .k{color:var(--muted)}
:root{--bg:#f3f6f7;--text:#16333c;--muted:#5f747e;--line:#dfe8e9;--accent:#076e68;--accent-soft:#e0f3ef;--ok:#088065;--warn:#d38b24;--bad:#b93846}
body{font-variant-numeric:tabular-nums;--rail:208px}
.console .wrap{max-width:1440px;margin:auto;padding:32px clamp(22px,3.4vw,58px) 40px calc(var(--rail) + clamp(22px,3.4vw,58px))}
aside{position:fixed;inset:0 auto 0 max(0px,calc(50vw - 720px));background:white;border-right:1px solid var(--line);width:var(--rail);padding:30px 16px 24px;display:flex;flex-direction:column;overflow:auto;z-index:3}
.brand{display:flex;align-items:center;gap:11px;font:bold 20px/1.1 'Segoe UI',sans-serif;padding:0 9px 12px}.brand svg{width:40px}.brand small{display:block;font:500 12px/1.5 'Microsoft YaHei',sans-serif;color:var(--muted);margin-top:3px}
.side-end{margin-top:auto;border-top:1px solid var(--line);padding:20px 12px 0;font-size:13px}.side-end .sub{margin-top:8px}
nav{display:grid;border:0;gap:4px}nav small{color:var(--muted);font-size:12px;padding:22px 14px 6px}
nav button,nav button.on{border:0;border-radius:10px;display:flex;align-items:center;gap:12px;padding:12px 14px;white-space:nowrap;font-size:14px}nav button:hover,tbody tr:hover{background:#f4f8f8}nav button.on{background:var(--accent-soft)}nav svg{width:19px;height:19px;flex:none}
header{margin-bottom:24px;gap:10px}h1{font-size:24px;letter-spacing:-.6px}h2{font-size:16px;margin:0 0 16px;display:flex;justify-content:space-between;align-items:center}.pill{font-size:12px;padding:6px 10px}.dot.ok{box-shadow:0 0 0 3px #e4f6ef}
.section,.overview-grid{margin-bottom:18px}.card{min-width:0;padding:22px;border-radius:16px;box-shadow:0 3px 8px #1b3d4804}.card .k{font-size:13px}.card .v{font-size:26px;font-weight:650;line-height:1.35}.card .note,.link{margin-top:8px;font-size:13px}.link{background:none;color:var(--accent);cursor:pointer;font-family:inherit;padding:0;border:none}h2 .link{margin:0}.link:hover,a:hover{text-decoration:underline}
.hero{display:flex;align-items:center;position:relative;overflow:hidden;isolation:isolate;background:linear-gradient(100deg,#103f4b 30%,#186466 59%,#afe4d4);min-height:208px;border-radius:18px;color:white;padding:26px 30px}.hero svg{position:absolute;height:100%;right:0;bottom:0;z-index:-2;max-width:62%}.hero:before{content:'';position:absolute;inset:0;z-index:-1;background:linear-gradient(90deg,#103f4b 12%,#104751 38%,transparent 76%)}.hero-copy{width:60%;overflow-wrap:anywhere}.hero .k,.runtime{color:#c3e5e1;font-size:13px}#c-task{font-weight:650;font-size:clamp(24px,2.4vw,34px);margin:5px 0}#c-task-note{color:#e0f5ee;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}.runtime{margin-top:22px;display:flex;align-items:center;gap:10px;flex-wrap:wrap}.runtime strong{font-size:18px;color:white}.runtime span{font-size:12px}
.metrics,.overview-grid{display:grid;gap:16px;grid-template-columns:repeat(3,minmax(0,1fr))}.metrics .card{padding:18px 22px}.overview-grid{grid-template-columns:minmax(0,1fr) minmax(270px,32%);align-items:start}.events{grid-area:1/1}.session{grid-area:1/2}.kv{grid-template-columns:100px minmax(0,1fr);row-gap:12px;overflow-wrap:anywhere}.session .kv{grid-template-columns:74px minmax(0,1fr)}.session .kv .k{margin:0}.hr{margin:18px 0}
#recent-events,#alerts{max-height:340px}#recent-events,#alerts,#log-table,#cmd-table,#diag-result,#wl-list,#pending-openids{overflow:auto;scrollbar-width:thin}table{font-size:13px}td,th{padding:12px 10px;vertical-align:middle;line-height:1.6}th{background:#f3f7f7;position:sticky;top:0;z-index:1}td{overflow-wrap:anywhere}td:first-child{color:#526c77}.tag{white-space:nowrap;font-size:12px;padding:2px 8px}.empty{background:#f7fafa;border-radius:10px;padding:32px 12px}.hint,.sub{font-size:13px}.mono{font-family:Consolas,monospace}pre{line-height:1.8}#report-text pre,#fishing-text pre,#bench-result pre{font-size:14px;overflow-wrap:anywhere}
button.act{font-weight:500;padding:9px 16px;border-radius:9px;min-height:38px}button.act:hover{background:#075954}button.act.ghost:hover{background:var(--accent-soft);border-color:#b0d8d1;color:var(--accent)}button:focus-visible,a:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible{outline:3px solid #54b9ae;outline-offset:2px}input,select,textarea{min-width:0;max-width:100%;padding:10px 12px}label.field{min-width:0;font-weight:500}label.inline{margin:0;padding:11px 0;border-top:1px solid #edf2f2;cursor:pointer;gap:12px}label.inline input{appearance:none;flex:none;width:36px;height:21px;padding:3px;border:none;border-radius:16px;background:#a3b4bc;cursor:pointer;margin:0}label.inline input:checked{background:var(--accent)}label.inline input:before{display:block;content:'';width:15px;height:15px;background:white;border-radius:50%}label.inline input:checked:before{transform:translateX(15px)}.inline+.grid{margin-top:14px}.grid{grid-template-columns:repeat(auto-fit,minmax(min(100%,220px),1fr));gap:14px}.shot{display:block;margin-inline:auto}#settings-msg{color:var(--accent)}#settings-msg:not(:empty){position:fixed;bottom:20px;right:24px;padding:12px 18px;border-radius:12px;background:var(--card,white);box-shadow:0 4px 22px #13284826;z-index:10;max-width:75vw;pointer-events:none}
@media(max-width:1050px){.overview-grid{grid-template-columns:1fr}.session,.events{grid-area:auto}.session .kv{grid-template-columns:96px minmax(0,1fr)}#sync{display:block;order:5;width:100%}.hero-copy{width:66%}.hero:before{background:linear-gradient(90deg,#103f4b 30%,#104751e6 54%,transparent 88%)}}
@media(max-width:900px){.console .wrap{padding:0 20px 30px}aside{position:static;width:auto;margin:0 -20px 22px;padding:16px 20px 10px;display:grid;grid-template-columns:1fr auto;border:0;border-bottom:1px solid var(--line)}.brand{padding:0;font-size:18px}.brand svg{width:34px}.side-end{grid-area:1/2;border:0;margin:auto 0;padding:0;text-align:right}.side-end .sub{margin:0;font-size:11px}nav{display:flex;grid-column:1/-1;overflow:auto;flex-wrap:nowrap;margin:14px 0 0;padding-bottom:4px}nav small{display:none}nav button,nav button.on{padding:10px;gap:6px;font-size:13px}#sync{width:auto;order:0}}
@media(max-width:650px){.console .wrap{padding-inline:14px}aside{margin-inline:-14px;padding-inline:14px}.card,.metrics .card{padding:16px;border-radius:13px}.metrics{grid-template-columns:1fr 1fr;gap:10px}.metrics .card:first-child{grid-column:1/-1}.card .v{font-size:22px}.hero{padding:20px;min-height:180px}.hero-copy{width:78%}.hero svg{max-width:83%;right:-16%}.hero:before{background:linear-gradient(90deg,#103f4b 12%,#104751e8 57%,transparent)}.runtime{margin-top:14px}#c-limit{display:none}h1{font-size:21px}header{gap:6px;margin-bottom:16px}header>span[style]{flex-basis:100%!important;height:0}.pill{font-size:11px;padding:4px 7px}#sync{margin-left:auto}td,th{padding:10px 7px}table{min-width:480px}.kv{grid-template-columns:80px minmax(0,1fr)}.grid{grid-template-columns:1fr}.section,.overview-grid{margin-bottom:12px}.overview-grid{gap:12px}}
:root{--bg:#f6f7fb;--text:#354463;--muted:#63708a;--line:#e4eaf6;--accent:#376EB6;--accent-soft:#e5edff;--ok:#376EB6;--cloud:linear-gradient(110deg,#d9edff,#e6e5ff,#f0eaff)}
body{background:linear-gradient(165deg,#d9edff 0%,#e6e5ff 21%,#f6f7fb 68%) fixed;color:var(--text)}
nav svg,.hero:before{display:none}nav button.on,.round-link.act{background:var(--cloud);color:#305d9a;border:none;font-weight:600}
.hero{background:white;color:var(--text);gap:18px;justify-content:space-between;min-height:180px}.hero-copy{width:auto;flex:1;min-width:0}.round-link{order:2;flex:none}
.hero .k,.runtime,#c-task-note{color:var(--muted)}.card .v,.runtime strong,.session .kv b{color:var(--accent)}.runtime strong{font-size:22px}
.dot.ok{box-shadow:0 0 0 3px #e5edff}button.act:hover{background:#305d9a;color:white}button.act.ghost:hover{border-color:#b7caf1}button:focus-visible,a:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible{outline-color:#96c4f1}
th,.empty,nav button:hover,tbody tr:hover{background:#f4f7ff}td:first-child{color:var(--muted)}.card,.hero{box-shadow:0 4px 16px #4358a008;border:1px solid #e8edf8}
@media(max-width:650px){.hero{flex-direction:column;align-items:flex-start}.round-link{width:100%}}
"""

CONSOLE_HTML = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>MaaPetit QQ 助手 · 控制台</title><link rel="icon" href="/avatar.png"><style>__CSS__</style></head>
<body class="console"><div class="wrap">
<aside>
  <div class="brand"><img src="/avatar.png" width="46" height="46" alt=""><div>MaaPetit <small>QQ 助手</small></div></div>
  <nav aria-label="控制台导航">
    <small>监控</small>
    <button data-tab="overview" class="on" aria-current="page">运行概览</button>
    <button data-tab="logs">事件日志</button>
    <button data-tab="report">统计报表</button>
    <small>工具</small>
    <button data-tab="commands">指令说明</button>
    <button data-tab="bench">指令测试台</button>
    <small>系统</small>
    <button data-tab="settings">助手设置</button>
    <button data-tab="diag">运行诊断</button>
    <button data-tab="updates">版本更新<span id="update-dot" hidden style="color:var(--accent);margin-left:6px">●</span></button>
  </nav>
  <div class="side-end"><a href="/wizard">初始化向导 ↗</a><div class="sub">v__VERSION__ · 仅本机访问</div></div>
</aside>
<header>
  <h1 id="page-title">运行概览</h1><span id="sync" class="sub" role="status">同步中…</span><span style="flex:1"></span>
  <span class="pill"><i id="dot-host" class="dot"></i><span id="host-text">宿主检测中</span></span>
  <span class="pill"><i id="dot-qq" class="dot"></i><span id="qq-text">QQ 检测中</span></span>
  <span class="pill"><i id="dot-src" class="dot"></i><span id="src-text">数据源</span></span>
</header>
<div id="healthbar" role="alert"></div>
<section id="tab-overview" class="panel on">
  <div class="hero section">
    <button class="act round-link" onclick="go('report')">查看统计报表</button>
    <div class="hero-copy"><div class="k">当前任务</div><div id="c-task">—</div><div id="c-task-note"></div>
    <div class="runtime">已运行 <strong id="c-elapsed">—</strong><span id="c-limit"></span></div>
    <div class="row" style="margin-top:14px"><button id="control-start" class="act" onclick="controlTask('start')">启动当前自动流</button><button id="control-stop" class="act ghost" onclick="controlTask('stop')">停止当前自动流</button><span class="hint" id="control-note" role="status"></span></div></div>
  </div>
  <div class="metrics section">
    <div class="card"><div class="k">今日任务</div><div class="v" id="c-today">—</div><div class="note" id="c-today-note"></div></div>
    <div class="card"><div class="k">今日事件</div><div class="v" id="c-events">—</div><button class="link" onclick="go('logs')">查看日志 →</button></div>
    <div class="card"><div class="k">累计上钩</div><div class="v" id="c-fish">—</div><div class="note" id="fish-note"></div></div>
  </div>
  <div class="overview-grid">
  <div class="card session">
    <h2>会话详情</h2>
    <div class="kv" id="session-kv"></div>
    <div class="hr"></div><div class="row"><button class="act" onclick="go('report')">查看报表</button><button class="act ghost" onclick="go('diag')">运行诊断</button></div>
  </div>
  <div class="card events">
    <h2>最近事件 <button class="link" onclick="go('logs')">全部日志 →</button></h2>
    <div id="recent-events"><div class="empty">加载中…</div></div>
  </div>
  </div>
  <div class="card section">
    <h2>推送与告警 <button class="link" onclick="go('settings')">推送设置 →</button></h2>
    <div id="alerts"><div class="empty">暂无告警</div></div>
  </div>
</section>

<section id="tab-logs" class="panel">
  <div class="card section">
    <div class="row" style="margin-bottom:12px">
      <input id="log-keyword" placeholder="关键字，如 停止 / 超时" style="flex:1;min-width:180px">
      <select id="log-severity"><option value="">全部级别</option><option value="critical">异常</option><option value="warn">警告</option><option value="info">信息</option></select>
      <input id="log-limit" type="number" value="120" min="10" max="500" style="width:90px">
      <button class="act" onclick="loadLogs()">筛选</button>
    </div>
    <div id="log-table"><div class="empty">加载中…</div></div>
    <div class="hr"></div>
    <div class="row">
      <span class="hint">D7 底层日志体积可达 GB 级，仅做尾部 2MB 采样，不全文加载。</span>
      <button class="act ghost" onclick="loadTail()">读取 maafw.log 尾部</button>
    </div>
    <pre id="tail-out" style="margin-top:12px;display:none"></pre>
  </div>
</section>

<section id="tab-report" class="panel">
  <div class="card section">
    <div class="row" style="margin-bottom:12px">
      <button class="act" onclick="loadReport(1)">日报</button>
      <button class="act ghost" onclick="loadReport(7)">周报</button>
      <button class="act ghost" onclick="loadFishing('daily')">今日钓鱼</button>
      <button class="act ghost" onclick="loadFishing('round')">本轮钓鱼</button>
      <button class="act ghost" onclick="loadFishing('total')">累计总账</button>
      <span style="flex:1"></span>
      <span class="hint" id="report-note"></span>
    </div>
    <div id="report-text" class="hint">选择日报或周报生成。</div>
  </div>
  <div class="card section">
    <h2>钓鱼统计</h2>
    <div id="fishing-text" class="hint">点「今日钓鱼」或「本轮钓鱼」生成。</div>
    <img id="fishing-img" class="shot" alt="钓鱼统计" style="display:none;margin-top:12px">
  </div>
</section>

<section id="tab-commands" class="panel">
  <div class="card section">
    <h2>全部指令</h2>
    <p class="hint">在 QQ 私聊里直接发送下面的指令，或用右侧「也可以这样说」里的口语表达。斜杠可省略。</p>
    <div id="cmd-table"><div class="empty">加载中…</div></div>
  </div>
</section>

<section id="tab-bench" class="panel">
  <div class="card section">
    <h2>指令测试台</h2>
    <p class="hint">输入任意文本，显示命中哪条指令与将返回什么，不会真的发 QQ。用于扩充词表。</p>
    <div class="row"><input id="bench-input" placeholder="例如：现在到底在干啥呀" style="flex:1"><button class="act" onclick="runBench()">测试</button></div>
    <div id="bench-result" style="margin-top:14px"></div>
  </div>
  <div class="card section">
    <h2>最近命中记录</h2>
    <div id="bench-recent"><div class="empty">暂无</div></div>
  </div>
</section>

<section id="tab-settings" class="panel">
  <div class="card section">
    <h2>运行控制</h2>
    <p class="hint">仅控制本机当前自动流；操作前会复核宿主进程和任务状态，并按已配置的 MaaPetit 全局快捷键发送一次。请先在宿主设置对应快捷键。面板按钮不受 QQ 白名单限制，控制台仅绑定本机。</p>
    <div class="grid">
      <label class="field">开始当前自动流快捷键<input id="s-start-hotkey" placeholder="Ctrl+Alt+F10" onkeydown="recordStartHotkey(event)"><span class="hint">在 MaaPetit 中设置相同的全局快捷键。仅支持 F1-F12 配合 Ctrl/Alt/Shift，排除 F5、F12。可能由前台程序接收，请避免冲突；宿主与机器人权限需一致，锁屏时不可用。</span></label>
      <label class="field">停止当前自动流快捷键<input id="s-stop-hotkey" placeholder="F11" onkeydown="recordStartHotkey(event)"><span class="hint">默认 F11；需与 MaaPetit「停止当前自动流」全局快捷键一致。</span></label>
    </div>
    <label class="inline"><input type="checkbox" id="s-start-enabled"> 允许白名单通过 QQ /启动（仅空闲时发送一次快捷键）</label>
    <label class="inline"><input type="checkbox" id="s-stop-master" onchange="syncOptions()"> 启用停止快捷键（控制台和 QQ）</label>
    <label class="inline"><input type="checkbox" id="s-stop-enabled"> 允许白名单 QQ 停止（/停止，仅运行时发送一次快捷键）</label>
    <button class="act" onclick="saveSettings()">保存设置</button>
  </div>
  <div class="card section">
    <h2>消息推送与告警</h2>
    <label class="inline"><input type="checkbox" id="s-quiet-enabled" onchange="syncOptions()"> 启用免打扰（本机时间，支持跨午夜）</label>
    <p class="hint">开启后，时段内不发启动、完成、暂停和定时通知，日报延后，紧急告警仍发送。关闭后保留时间设置。</p>
    <div class="grid">
      <label class="field">日报时间<input id="s-report-time" type="time" required></label>
      <label class="field">免打扰开始<input id="s-quiet-start" placeholder="01:00"></label>
      <label class="field">免打扰结束<input id="s-quiet-end" placeholder="05:40"></label>
      <label class="field">同类告警去重（分钟）<input id="s-dedupe" type="number" min="1" max="120"></label>
      <label class="field">连续失败阈值<input id="s-streak" type="number" min="2" max="10"></label>
      <label class="field">静默判定（分钟）<input id="s-silent" type="number" min="5" max="240"></label>
    </div>
    <label class="inline"><input type="checkbox" id="s-task-stopped"> 任务异常停止告警</label>
    <label class="inline"><input type="checkbox" id="s-host-exit"> 宿主退出告警</label>
    <label class="inline"><input type="checkbox" id="s-streak-on"> 连续失败告警</label>
    <label class="inline"><input type="checkbox" id="s-silent-on"> 长时间无进展提示</label>
    <label class="inline"><input type="checkbox" id="s-daily"> 每日推送日报（本机时间，统计日从 06:00 开始，发送上一统计日）</label>
    <label class="inline"><input type="checkbox" id="s-completion"> 任务正常完成也推送</label>
    <h3>任务开始与定时推送</h3>
    <p class="hint">任务开始立即发送「状态」文案，不依赖定时推送。要收到实时全屏，请同时开启远程截图和附图。</p>
    <p class="hint">有钓鱼数据时推送本轮统计图。开启截图后，整张桌面会嵌入图底部，可能包含其他窗口。手动 /状态 单独回复任务文字与全屏截图，受远程截图总开关控制。</p>
    <label class="inline"><input type="checkbox" id="s-periodic"> 按间隔推送本轮统计</label>
    <label class="inline"><input type="checkbox" id="s-periodic-start"> 任务开始时立即推一条</label>
    <label class="inline"><input type="checkbox" id="s-status-shot"> 开始和间隔通知附带桌面全屏截图（需开启远程截图，发送给白名单）</label>
    <div class="grid">
      <label class="field">推送间隔（分钟）<input id="s-periodic-min" type="number" min="1" max="1440"></label>
    </div>
    <h3>截图与渔获提醒</h3>
    <label class="inline"><input type="checkbox" id="s-no-catch"> 无渔获提醒（需同时在 MaaPetit 任务选项里勾选「连续 5 分钟无渔获时提醒」）</label>
    <label class="inline"><input type="checkbox" id="s-shot"> 允许远程截图</label>
    <label class="inline"><input type="checkbox" id="s-radiant"> 焕彩推送优先使用宿主截图（独立于远程截图开关）</label>
    <label>等待上限（毫秒）<input type="number" id="s-rad-wait" min="500" max="10000"></label>
    <label>宿主截图目录<input id="s-rad-dir" maxlength="512" placeholder="默认 config/fishing_screenshots"></label>
    <p>请在 MaaPetit 开启「焕彩鱼获自动截图」并保留 UID 遮挡。找不到宿主图或关闭优先开关时，若允许远程截图，会发送整个桌面，可能包含 UID 和其他窗口。</p>
    <div class="grid">
      <label class="field">常规截图最小间隔（秒，手动截图和新鲜帧除外）<input id="s-shot-interval" type="number" min="8" max="120"></label>
      <label class="field">截图复用缓存（秒）<input id="s-shot-cache" type="number" min="5" max="120"></label>
    </div>
    <button class="act" onclick="saveSettings()">保存设置</button>
  </div>
  <div class="card section">
    <h2>自启动与托盘</h2>
    <label class="inline"><input type="checkbox" id="s-autostart"> 开机自动启动</label>
    <div class="grid">
      <label class="field">托盘图标
        <select id="s-tray-mode">
          <option value="always">总是显示</option>
          <option value="follow">随 MaaPetit 显示/隐藏</option>
          <option value="off">不显示</option>
        </select>
      </label>
      <label class="field">日志保留（天）<input id="s-retention" type="number" min="3" max="90"></label>
    </div>
    <div class="row"><button class="act" onclick="saveSettings()">保存设置</button><span class="hint" id="settings-msg"></span></div>
  </div>
  <div class="card section">
    <h2>白名单</h2>
    <p class="hint">QQ 私聊（C2C）只下发 <span class="mono">user_openid</span>，不提供 QQ 号。请把控制台捕获到的 openid 加入白名单，也可直接粘贴 <span class="mono">openid:xxx</span>。</p>
    <div class="row"><input id="wl-input" placeholder="openid:xxxx 或 QQ 号" style="flex:1"><button class="act" onclick="addWhitelist()">添加</button></div>
    <div id="wl-list" style="margin-top:12px"></div>
    <div class="hr"></div>
    <h2>待授权 openid（非白名单消息仅计数）</h2>
    <div id="pending-openids"><div class="empty">暂无</div></div>
  </div>
</section>

<section id="tab-updates" class="panel">
  <div class="card section">
    <h2>当前版本 v__VERSION__</h2>
    <div class="row"><label for="update-channel">更新渠道</label>
      <select id="update-channel" disabled onchange="saveChannel()"><option value="stable">正式版</option><option value="beta">测试版</option></select>
      <span class="hint" id="channel-status" role="status"></span></div>
    <p class="hint">正式版只提醒稳定更新。测试版同时接收预发布和正式版提醒。切换后自动保存，不会更改已安装的版本。</p>
    <div class="row"><button class="act" id="update-check" onclick="checkUpdates(true)">检查更新</button>
      <a id="release-link" href="https://github.com/Aholefish/maapetit-qqbot/releases" target="_blank" rel="noopener noreferrer">前往 GitHub Releases</a></div>
    <p id="update-state" role="status">正在检查更新…</p>
    <h2 id="remote-title">渠道最新版本 · 更新日志</h2>
    <div id="remote-notes" style="white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.8"></div>
    <p class="hint">打开控制台时自动检查，之后每 6 小时检查一次。手动检查间隔 1 分钟。仅提醒，不自动安装。</p>
  </div>
  <div class="card section"><h2>更新日志</h2><div id="release-history">正在读取本机日志…</div></div>
</section>
<section id="tab-diag" class="panel">
  <div class="card section">
    <div class="row"><button class="act" onclick="runDiag()">运行诊断</button><span class="hint" id="diag-note"></span></div>
    <div id="diag-result" style="margin-top:14px"><div class="empty">尚未运行</div></div>
  </div>
  <div class="card section">
    <h2>当前画面 / 失败现场</h2>
    <div class="row" style="margin-bottom:10px"><button class="act ghost" onclick="loadShot()">取一张画面</button><span class="hint" id="shot-note"></span></div>
    <img id="shot-img" class="shot" style="display:none">
  </div>
  <div class="card section">
    <h2>测试告警</h2>
    <p class="hint">给白名单推送一条测试消息，验证 QQ 通道（mock 模式下只写本地 outbox）。</p>
    <button class="act ghost" onclick="testAlert()">发送测试告警</button><span class="hint" id="alert-msg"></span>
  </div>
</section>

<div class="hr"></div>
<p class="sub">只读宿主数据，不修改 MaaPetit 文件 · 远程启动开启后仅在确认空闲时发送开始快捷键 · AppSecret 以 DPAPI 加密存储</p>
</div>
<script>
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
    const phaseLabel = s.task.running ? '运行中' : !host.alive ? '宿主未启动' : ({idle:'空闲',preparing:'准备中'})[s.task.phase] || '状态待确认';
    $('c-task').textContent = s.task.label || phaseLabel;
    $('c-task-note').textContent = s.task.running && s.task.last_message || phaseLabel;
    $('c-task-note').textContent = s.task.phase === 'running' && s.task.paused ? '宿主已暂停当前自动流' : $('c-task-note').textContent;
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
  const kinds = {status_start:'任务开始',status_periodic:'间隔通知',daily:'日报',stopped:'异常停止',completion:'完成',radiant:'焕彩',host_exit:'宿主退出',silent:'静默任务',streak:'连续失败'};
  const rows = alerts.slice(0,8).map(a=>`<tr><td class="mono" style="white-space:nowrap">${esc(a.at)}<br>${esc(kinds[a.kind] || a.kind)}</td><td><span class="tag ${a.sent?'ok':a.status==='发送失败'?'bad':''}">${esc(a.status)}</span><div class="hint">${esc(a.detail)}</div></td><td style="white-space:pre-wrap">${esc(a.text)}</td></tr>`).join('');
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
    out.textContent = data.lines.length ? data.lines.join('\\n') : '未找到可读的 maafw.log';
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
    $('s-dedupe').value = s.dedupe_minutes; $('s-streak').value = s.streak_threshold; $('s-silent').value = s.silent_minutes;
    $('s-task-stopped').checked = s.task_stopped; $('s-host-exit').checked = s.host_exit;
    $('s-streak-on').checked = s.failure_streak; $('s-silent-on').checked = s.silent_task;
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
    dedupe_minutes: +$('s-dedupe').value, streak_threshold: +$('s-streak').value, silent_minutes: +$('s-silent').value,
    task_stopped: $('s-task-stopped').checked, host_exit: $('s-host-exit').checked,
    failure_streak: $('s-streak-on').checked, silent_task: $('s-silent-on').checked,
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
</script></body></html>
"""

WIZARD_HTML = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>初始化 · MaaPetit QQ 助手</title><link rel="icon" href="/avatar.png"><style>__CSS__</style></head>
<body><div class="wrap" style="max-width:760px">
<header><h1>初始化向导</h1><span class="sub">三步完成，之后全自动</span></header>
<div id="step-1" class="card section">
  <h2>① MaaPetit 安装路径</h2>
  <p class="hint">自动探测结果如不对，请手动填写 MaaPetit.exe 所在目录。</p>
  <div class="row"><input id="host-path" style="flex:1" placeholder="E:\\buff\\maapetit"><button class="act ghost" onclick="detect()">自动探测</button></div>
  <p class="hint" id="host-hint" style="margin-top:8px"></p>
</div>
<div class="card section">
  <h2>② QQ 机器人凭据</h2>
  <p class="hint">在 QQ 开放平台机器人资料页获取。AppSecret 会用 Windows DPAPI 加密后存本地，控制台只显示后四位。</p>
  <label class="field">AppID<input id="appid" placeholder="102xxxxxx"></label>
  <label class="field">AppSecret<input id="secret" type="password" placeholder="仅本地加密保存"></label>
  <label class="field">Bot Token（可选）<input id="token" placeholder="如平台要求"></label>
</div>
<div class="card section">
  <h2>③ 白名单</h2>
  <p class="hint">QQ 私聊只下发 user_openid。可先留空完成初始化，收到第一条私聊后在控制台「设置」里一键加入白名单。</p>
  <label class="field">openid 或 QQ 号（每行一个）<textarea id="whitelist" placeholder="openid:xxxxx"></textarea></label>
</div>
<div class="row section">
  <button class="act" onclick="save()">保存并自检</button>
  <span class="hint" id="msg"></span>
</div>
<div id="check" class="card section" style="display:none"><h2>自检结果</h2><div id="check-body"></div></div>
<div class="section"><a href="/">← 返回控制台</a></div>
</div>
<script>
const $ = (id)=>document.getElementById(id);
async function api(url, options){
  const res = await fetch(url, Object.assign({credentials:'include'}, options||{}));
  if(!res.ok) throw new Error((await res.text()).slice(0,200));
  return res.json();
}
async function detect(){
  $('host-hint').textContent='探测中…';
  const r = await api('/api/detect-host');
  if(r.host_path){ $('host-path').value = r.host_path; $('host-hint').textContent = r.detail; }
  else $('host-hint').textContent = r.detail;
}
async function save(){
  $('msg').textContent='保存中…';
  const payload = {
    host_path: $('host-path').value.trim(), appid: $('appid').value.trim(), secret: $('secret').value,
    token: $('token').value.trim(), whitelist: $('whitelist').value.split(/\\n+/).map(s=>s.trim()).filter(Boolean)
  };
  try{
    const r = await api('/api/setup', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)});
    $('msg').textContent = r.detail;
    $('check').style.display='block';
    $('check-body').innerHTML = `<div class="kv">${r.checks.map(c=>`<div class="k">${c.label}</div><div>${c.ok?'<span class="tag ok">通过</span>':'<span class="tag bad">待处理</span>'} ${c.detail||''}</div>`).join('')}</div>`;
  }catch(e){ $('msg').textContent='保存失败：'+e.message; }
}
(async()=>{ try{ const r = await api('/api/setup-state'); if(r.host_path) $('host-path').value=r.host_path; if(r.appid) $('appid').value=r.appid; }catch(e){} })();
</script></body></html>
"""
