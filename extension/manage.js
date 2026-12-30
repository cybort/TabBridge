const api=globalThis.browser||chrome;
const $=id=>document.getElementById(id);
const selected=new Set();
let rules=[],active=null,visible=[],anchor=null,revision=0,applied=0,timer;
const datePart=(v)=>String(v).padStart(2,'0');
function date(ts,day=false){
  if(!ts) return '尚未授权';
  const t=new Date(ts);
  return t.getFullYear()+'-'+datePart(t.getMonth()+1)+'-'+datePart(t.getDate())+
    (day?'':' '+[t.getHours(),t.getMinutes(),t.getSeconds()].map(datePart).join(':'));
}
function tell(text){
  clearTimeout(timer);
  $('message').textContent=text;
  $('message').hidden=false;
  timer=setTimeout(()=>$('message').hidden=true,3000);
}
async function request(op,data={}){
  const id=++revision;
  const result=await api.runtime.sendMessage({op,...data});
  if(result.error) throw Error(result.error);
  if(id<applied)return;
  applied=id;
  rules=result.rules;
  active=result.active;
  render();
}
function refresh(){request('list').catch(e=>tell(e.message));}
function node(tag,cls,text){
  const el=document.createElement(tag);
  if(cls)el.className=cls;
  if(text!=null)el.textContent=text;
  return el;
}
function pick(items,on){
  for(const r of items) on?selected.add(r.url):selected.delete(r.url);
  sync();
}
function sync(){
  const mark=(box,items)=>{
    const n=items.filter(r=>selected.has(r.url)).length;
    box.checked=!!n && n===items.length;
    box.indeterminate=!!n && n<items.length;
    box.disabled=!items.length;
  };
  mark($('all'),visible);
  for(const box of document.querySelectorAll('.group input'))mark(box,box.items);
  document.querySelectorAll('.row').forEach((el,i)=>{
    const on=selected.has(visible[i].url);
    el.classList.toggle('selected',on);
    el.querySelector('input').checked=on;
  });
  $('count').textContent='共 '+visible.length+' 项 · 已选 '+selected.size;
  for(const id of ['clear','allow','deny','remove']) $(id).disabled=!selected.size;
  $('invert').disabled=!visible.length;
}
async function edit(urls,enabled,remove=false){
  if(!urls.length)return;
  if(remove && !confirm('删除选中的 '+urls.length+' 条记录？删除会终止对应共享，以后可从弹窗重新授权。要持续阻止共享，请选择停用。'))return;
  try{
    await request(remove?'delete':'set',{urls,enabled});
    selected.clear();anchor=null;sync();
    tell((remove?'已删除':enabled?'已启用':'已停用')+' '+urls.length+' 项');
  }catch(e){tell(e.message);refresh();}
}
function render(){
  const q=$('query').value.trim().toLowerCase();
  const filter=$('filter').value,group=$('group').value,sort=$('sort').value;
  const subset=rules.filter(r=>(filter==='all'||r.enabled===(filter==='on')) &&
    (r.url.toLowerCase().includes(q)||decoded(r.url).toLowerCase().includes(q)));
  const byURL=(a,b)=>a.url.localeCompare(b.url,'zh-CN',{numeric:true})||a.url.localeCompare(b.url);
  subset.sort((a,b)=>{
    if(sort==='az'||sort==='za')return byURL(a,b)*(sort==='az'?1:-1);
    if(Boolean(a.granted)!==Boolean(b.granted))return a.granted?-1:1;
    return ((a.granted||0)-(b.granted||0))*(sort==='new'?-1:1)||byURL(a,b);
  });
  const groups=new Map();
  for(const r of subset){
    const key=group==='day'?date(r.granted,true):group==='site'?new URL(r.url).origin:'';
    if(!groups.has(key))groups.set(key,[]);
    groups.get(key).push(r);
  }
  const entries=[...groups];
  if(group==='day') entries.sort(([a],[b])=>a===b?0:a==='尚未授权'?1:b==='尚未授权'?-1:a.localeCompare(b)*(sort==='old'?1:-1));
  if(group==='site') entries.sort(([a],[b])=>a.localeCompare(b,'zh-CN',{numeric:true})*(sort==='za'?-1:1));
  visible=entries.flatMap(([,items])=>items);
  const ids=new Set(visible.map(r=>r.url));
  for(const url of selected)if(!ids.has(url))selected.delete(url);
  if(!ids.has(anchor))anchor=null;
  $('status').textContent=rules.filter(r=>r.enabled).length+' 已启用  /  '+rules.length+' 个网址';
  $('live').hidden=!active;
  $('current').textContent=active||'';
  const list=document.createDocumentFragment();
  for(const [name,items] of entries){
    if(name){
      const header=node('label','group');
      const box=node('input');box.type='checkbox';box.items=items;
      box.onchange=()=>{anchor=null;pick(items,box.checked);};
      header.append(box,node('strong','',name),node('span','',items.length+' 项'));
      list.append(header);
    }
    for(const r of items){
      const line=node('div','line row');
      const box=node('input');box.type='checkbox';box.id='pick-'+list.childElementCount;
      box.onclick=e=>{
        if(e.shiftKey && anchor){
          const a=visible.findIndex(x=>x.url===anchor),b=visible.indexOf(r);
          if(a>=0)pick(visible.slice(Math.min(a,b),Math.max(a,b)+1),box.checked);
        }else pick([r],box.checked);
        anchor=r.url;
      };
      const label=node('label','address');
      label.htmlFor=box.id;
      label.title=r.url;
      const u=new URL(r.url);
      label.append(node('strong','',u.origin),node('span','',u.pathname));
      const toggle=node('button','toggle',r.enabled?'已启用':'已停用');
      toggle.setAttribute('role','switch');
      toggle.setAttribute('aria-checked',String(r.enabled));
      toggle.setAttribute('aria-label',(r.enabled?'停用 ':'启用 ')+r.url);
      toggle.onclick=()=>edit([r.url],!r.enabled);
      line.append(box,label,node('time','',date(r.granted)),toggle);
      list.append(line);
    }
  }
  if(!visible.length)list.append(node('div','empty',rules.length?'没有匹配的网址，请更换关键词或筛选条件。':'暂无记录。新增网址，或在页面上通过扩展弹窗完成首次共享。'));
  $('rows').replaceChildren(list);
  sync();
}
function decoded(value){try{return decodeURI(value);}catch{return value;}}
$('all').onchange=()=>{anchor=null;pick(visible,$('all').checked);};
$('invert').onclick=()=>{
  anchor=null;
  for(const r of visible)selected.has(r.url)?selected.delete(r.url):selected.add(r.url);
  sync();
};
$('clear').onclick=()=>{anchor=null;selected.clear();sync();};
$('allow').onclick=()=>edit([...selected],true);
$('deny').onclick=()=>edit([...selected],false);
$('remove').onclick=()=>edit([...selected],false,true);
$('disconnect').onclick=()=>request('disconnect',{url:active}).catch(e=>tell(e.message));
$('query').oninput=()=>{anchor=null;render();};
for(const id of ['filter','group','sort']) $(id).onchange=()=>{anchor=null;render();};
$('add').onclick=()=>{
  $('form').reset();$('error').textContent='';
  $('modal').showModal();$('url').focus();
};
$('cancel').onclick=()=>$('modal').close();
$('form').onsubmit=async e=>{
  e.preventDefault();
  try{
    await request('add',{url:$('url').value,enabled:$('enabled').checked});
    $('modal').close();$('filter').value='all';$('query').value='';
    selected.clear();render();tell('网址已保存');
  }catch(err){$('error').textContent=err.message;}
};
api.runtime.onMessage.addListener(m=>{if(m.type==='changed')refresh();});
window.addEventListener('focus',refresh);
refresh();
