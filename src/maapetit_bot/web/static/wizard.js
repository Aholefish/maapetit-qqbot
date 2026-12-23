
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
    token: $('token').value.trim(), whitelist: $('whitelist').value.split(/\n+/).map(s=>s.trim()).filter(Boolean)
  };
  try{
    const r = await api('/api/setup', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)});
    $('msg').textContent = r.detail;
    $('check').style.display='block';
    $('check-body').innerHTML = `<div class="kv">${r.checks.map(c=>`<div class="k">${c.label}</div><div>${c.ok?'<span class="tag ok">通过</span>':'<span class="tag bad">待处理</span>'} ${c.detail||''}</div>`).join('')}</div>`;
  }catch(e){ $('msg').textContent='保存失败：'+e.message; }
}
(async()=>{ try{ const r = await api('/api/setup-state'); if(r.host_path) $('host-path').value=r.host_path; if(r.appid) $('appid').value=r.appid; }catch(e){} })();
