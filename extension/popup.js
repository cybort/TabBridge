const api=globalThis.browser||chrome;
const $ = id => document.getElementById(id);
async function update(type) {
  $('start').disabled = true;
  try {
    const [tab] = await api.tabs.query({active:true,currentWindow:true});
    const state = await api.runtime.sendMessage({
      type, tabId:tab.id, key:$('key').value.trim(), write:$('write').checked,shot:$('shot').checked,video:$('video').checked,native:$('native').checked,extra:$('extra').value
    });
    $('status').textContent = state.message;
    $('form').hidden = state.active;
    $('stop').hidden = !state.active;
    $('pauseVideo').hidden = !state.recording;
    if (state.saved) $('key').placeholder = '已保存密钥，留空沿用';
    if (state.active) { $('key').value = ''; $('write').checked = $('shot').checked = $('native').checked = false; $('video').checked=false; $('video').disabled=true; $('native').disabled=true; $('extra').value=''; }
  } catch(e) { $('status').textContent = e.message; }
  finally { $('start').disabled = false; }
}
$('write').onchange=()=>{ $('native').disabled=!$('write').checked; if($('native').disabled) $('native').checked=false; };
$('hint').textContent=globalThis.browser?.runtime?.getBrowserInfo?'原生输入需要 Firefox 本机 BiDi 9222 端口。':'原生输入会附加 Chrome 调试器。';
$('start').onclick = async () => {
  try{
    const extra=$('extra').value;
    if(extra){
      const u=new URL(extra);
      if(!await api.permissions.request({origins:[u.protocol+'//'+u.hostname+'/*']})) throw Error('未获框架来源权限');
    }
    await update('start');
  }catch(e){$('status').textContent=e.message;}
};
async function listFrames(){
  const [tab]=await api.tabs.query({active:true,currentWindow:true});
  const origins=new Set();
  for(const f of await api.webNavigation.getAllFrames({tabId:tab.id})||[]){
    if(f.frameId && /^https?:/.test(f.url)) origins.add(new URL(f.url).origin);
  }
  if(tab.url) origins.delete(new URL(tab.url).origin);
  for(const origin of origins) $('extra').add(new Option(origin,origin));
}
listFrames().catch(()=>{});
$('stop').onclick = () => update('stop');
api.runtime.onMessage.addListener(m => { if (m.type === 'changed') update('status'); });
update('status');

$('manage').onclick=()=>api.runtime.openOptionsPage();

$('shot').onchange=()=>{ $('video').disabled=!$('shot').checked;if($('video').disabled)$('video').checked=false; };

$('pauseVideo').onclick=()=>update('pauseVideo');
