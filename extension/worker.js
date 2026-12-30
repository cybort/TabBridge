if(typeof importScripts==='function')importScripts('cadence.js');
const api=globalThis.browser||chrome;
const firefox=!!globalThis.browser?.runtime?.getBrowserInfo;
function check(s){if(session!==s) throw Error('Sharing ended');}
async function frames(s){
  const list=await api.webNavigation.getAllFrames({tabId:s.tabId});
  check(s);
  return list.map(({frameId,parentFrameId,url})=>{
    let origin;
    try{origin=new URL(url).origin;}catch{}
    return {frame:frameId,parent:parentFrameId,origin,
      allowed:!!origin && origin!=='null' && (origin===s.origin || s.extra===origin)};
  });
}
function bind(s,id,doc){
  check(s);
  const options={name:'tabbridge',frameId:id};
  if(!firefox && doc.documentId) options.documentId=doc.documentId;
  const port=api.tabs.connect(s.tabId,options);
  const entry={port,origin:doc.result,queue:Promise.resolve()};
  s.ports.set(id,entry);
  port.onDisconnect.addListener(()=>{
    if(s.ports.get(id)!==entry) return;
    s.ports.delete(id);
    entry.pending?.reject(Error('Frame disconnected'));
    if(id===0) stop(s,'文档已断开');
  });
  port.onMessage.addListener(data=>{
    const p=entry.pending;
    if(p && p.id===data.id) data.error?p.reject(Error(data.error)):p.resolve(data.result);
  });
  return entry;
}
async function send(s,id,op,args){
  check(s);
  let item=s.ports.get(id);
  if(!item){
    if(id===0 || args.ref) throw Error('Stale document');
    const f=(await frames(s)).find(x=>x.frame===id);
    if(!f?.allowed) throw Error('Frame not authorized');
    const [doc]=await api.scripting.executeScript({target:{tabId:s.tabId,frameIds:[id]},files:['page.js']});
    if(doc?.result!==f.origin) throw Error('Frame origin changed');
    item=bind(s,id,doc);
  }
  const job=item.queue.then(async()=>{
  check(s);
  if(s.ports.get(id)!==item)throw Error('Stale document');
  const uid=crypto.randomUUID();
  let timeout;
  try {
    return await new Promise((resolve,reject)=>{
      item.pending={id:uid,resolve,reject};
      timeout=setTimeout(()=>reject(Error('Frame timeout')),4000);
      item.port.postMessage({id:uid,op,args});
    });
  }finally{clearTimeout(timeout);item.pending=null;}
  });
  item.queue=job.catch(()=>{});
  return job;
}
async function foreground(s){
  const [tab]=await api.tabs.query({active:true,lastFocusedWindow:true});
  check(s);
  if(tab?.id!==s.tabId) throw Error('Bring the shared tab to front');
  return tab.windowId;
}
async function cdp(s,op,a){
  const target={tabId:s.tabId};
  if(!s.attached){
    await api.debugger.attach(target,'1.3');
    if(session!==s){await api.debugger.detach(target); throw Error('Stopped');}
    s.attached=true;
  }
  await foreground(s);
  if(a.when){
    const verdict=await guard(s,a);
    if(!verdict.ok)return verdict;
  }
  if(a.visual_frame)await verifyVisual(s,{frame:a.visual_frame,view_id:a.view_id},false);
  if(s.visual)s.visual.observedAt=0;
  const emit=async(kind,params)=>{
    check(s);
    await api.debugger.sendCommand(target,'Input.dispatch'+kind+'Event',params);
  };
  if(op==='key'){
    const codes={Backspace:8,Tab:9,Enter:13,Escape:27,Space:32,PageUp:33,PageDown:34,End:35,Home:36,ArrowLeft:37,ArrowUp:38,ArrowRight:39,ArrowDown:40,Delete:46};
    const upper=a.key.toUpperCase();
    const key=a.key==='Space'?' ':a.key.length===1 && a.shift?upper:a.key;
    const code=a.key.length===1?(/\d/.test(key)?'Digit':'Key')+upper:a.key;
    const keyArgs={key,code,modifiers:a.shift?8:0,windowsVirtualKeyCode:codes[a.key]||upper.charCodeAt(0)};
    const text=key==='Enter'?'\r':key.length===1?key:'';
    await emit('Key',{...keyArgs,type:'keyDown',text});
    await emit('Key',{...keyArgs,type:'keyUp'});
  }else{
    const {x,y,action,end_x,end_y}=a;
    const mouse=(type,extra={})=>emit('Mouse',{type,x,y,...extra});
    await mouse('mouseMoved');
    if(action==='wheel') await mouse('mouseWheel',{deltaX:0,deltaY:a.dy});
    else if(action!=='move'){
      for(let i=1;i<=(action==='double'?2:1);i++){
        const button={button:'left',clickCount:i};
        await mouse('mousePressed',{...button,buttons:1});
        let pos={x,y};
        try{
          if(action==='drag') for(let j=1;j<=8;j++){
            pos={x:x+(end_x-x)*j/8,y:y+(end_y-y)*j/8};
            await mouse('mouseMoved',{...pos,button:'left',buttons:1});
          }
        }finally{await mouse('mouseReleased',{...button,...pos,buttons:0});}
      }
    }
  }
  return {backend:'cdp',dispatched:op};
}
async function route(s,{op,args:a}){
  const guarded=op==='visual_mouse'||op==='visual_verify';
  if(guarded){
    if(!a.visual_frame||!a.view_id)throw Error('Visual guard requires frame and view IDs');
    op=op==='visual_mouse'?'mouse':'verify';
  }else if((op==='mouse'||op==='verify')&&a.visual_frame)throw Error('Use dedicated guarded visual operation');
  if(op==='stream')return streamControl(s,a);
  if(op==='frames') return frames(s);
  if(op==='screenshot'||op==='visual'){
    if(!s.shot) throw Error('Screenshot permission required');
    if(op==='screenshot')return (await capture(s)).raw;
    if(a.canvas_protocol!=null&&(a.canvas_protocol!==1||!a.motion))throw Error('Negotiated canvas requires motion=true and protocol 1');
    if(a.wait_ms&&a.wait_stable_ms)throw Error('Choose one visual wait mode');
    if(a.wait_stable_ms){
      const deadline=performance.now()+a.wait_stable_ms;
      let candidate=await prepareVisual(s,a);
      while(!candidate.stability.stable&&performance.now()<deadline){
        const remaining=deadline-performance.now();
        if(a.source==='snapshot'){
          // Snapshot cadence is rate-limited by the browser, and stability is a soft deadline.
          await new Promise(resolve=>setTimeout(resolve,Math.min(80,Math.max(0,remaining))));
          if(performance.now()>=deadline)break;
          candidate=await prepareVisual(s,a);
        }else{
          const next=await prepareVisual(s,a,{after:candidate.frame.sequence,wait:remaining,allowTimeout:true});
          if(!next)break;
          candidate=next;
        }
      }
      return visual(s,a,candidate,!candidate.stability.stable);
    }
    const deadline=performance.now()+a.wait_ms;
    while(true){
      const result=await visual(s,a);
      if(result.kind!=='unchanged'||performance.now()>=deadline) return result;
      await new Promise(resolve=>setTimeout(resolve,Math.min(200,Math.max(0,deadline-performance.now()))));
      check(s);
    }
  }
  if(op==='ocr_capture'||op==='ocr_verify'){
    if(!s.shot)throw Error('Screenshot permission required');
    return verifyVisual(s,a,op==='ocr_capture');
  }
  if(op!=='snapshot' && !s.write) throw Error('Read-only session');
  if(op==='preflight'||op==='after'){
    if(!s.native)throw Error('Native input permission required');
    if(a.images&&!s.shot)throw Error('Screenshot permission required');
    await foreground(s);
    if(op==='after')return guard(s,a,true);
    return firefox?'bidi':'cdp';
  }
  if(['mouse','key','verify','cleanup'].includes(op)){
    if(!s.native) throw Error('Native input permission required');
    if(op==='cleanup') return send(s,0,op,{});
    await foreground(s);
    if(a.visual_frame){
      const proof=await verifyVisual(s,{frame:a.visual_frame,view_id:a.view_id},false);
      const [rx,ry,rw,rh]=proof.region;
      const inside=(x,y)=>x>=rx&&y>=ry&&x<rx+rw&&y<ry+rh;
      if(!inside(a.x,a.y)||a.end_x!=null&&a.end_y!=null&&!inside(a.end_x,a.end_y))
        throw Error('Guarded coordinates must lie within the observed region');
    }
    const view=await send(s,0,op==='verify'?'verify':'probe',{native:true,marker:firefox?a.marker:null});
    if(op==='verify'){
      if(s.visual)s.visual.observedAt=0;
      return a.when?guard(s,a):true;
    }
    if(op==='mouse' && (a.x>=view.width || a.y>=view.height || (a.action==='drag' && (a.end_x>=view.width || a.end_y>=view.height)))) throw Error('Outside viewport');
    s.refs.clear();
    if(firefox) return {backend:'bidi',url:view.url,marker:a.marker};
    return cdp(s,op,a);
  }
  const id=a.ref?s.refs.get(a.ref):a.frame??0;
  if(id===undefined) throw Error('Stale ref');
  if(op!=='scroll') s.refs.clear();
  if(op!=='snapshot' && s.visual)s.visual.observedAt=0;
  const value=await send(s,id,op,a);
  if(op==='snapshot'){
    value.frame=id;
    for(const e of value.controls) s.refs.set(e.ref,id);
  }
  return value;
}
let session;
let notice = '未共享 · 仅限当前文档';
api.storage.local.setAccessLevel?.({accessLevel:'TRUSTED_CONTEXTS'});
function stop(s, message = '已停止共享') {
  if (!s || session !== s) return;
  endStream(s);
  session = null;
  s.visual=null;s.observation=null;
  notice = message;
  clearInterval(s.timer);
  for(const entry of s.ports.values()) entry.port.disconnect();
  if(s.attached) api.debugger.detach({tabId:s.tabId}).catch(()=>{});
  s.ws?.close();
  api.action.setBadgeText({text:''});
  api.runtime.sendMessage({type:'changed'}).catch(()=>{});
}
const hex = arr => Array.from(arr, n => n.toString(16).padStart(2,'0')).join('');
async function attach(s, key) {
  const [doc] = await api.scripting.executeScript({
    target:{tabId:s.tabId}, files:['page.js']
  });
  if (!doc?.result || session !== s) throw Error('请在普通 HTTP(S) 页面授权');
  s.origin = doc.result;
  bind(s,0,doc);
  const view=await send(s,0,'probe',{});
  s.url=normalize(view.url);
  if(new URL(s.url).origin!==s.origin) throw Error('页面已变化');
  const {rules=[]}=await api.storage.local.get('rules');
  if(rules.some(r=>r.url===s.url && !r.enabled)) throw Error('该网址已停用，请先在授权管理中启用');
  check(s);
  const enc = new TextEncoder();
  const secret = await crypto.subtle.importKey('raw',enc.encode(key),{name:'HMAC',hash:'SHA-256'},false,['sign']);
  const sign = async text => hex(new Uint8Array(await crypto.subtle.sign('HMAC',secret,enc.encode(text))));
  if(session !== s) throw Error("Stopped");
  const ws = s.ws = new WebSocket('ws://127.0.0.1:18743');
  ws.onclose = () => stop(s,'连接已关闭，请检查 MCP 服务和密钥');
  let pair;
  await new Promise((resolve,reject)=>{
    const timeout = setTimeout(()=>reject(Error('配对超时，请检查服务和密钥')),5000);
    ws.onclose = e => {
      clearTimeout(timeout);
      const reason = e.code===4001?'已有页面连接':'连接已断开，请检查 MCP 服务和密钥';
      stop(s,reason);
      reject(Error(reason));
    };
    ws.onmessage = async ({data})=>{
      if (session !== s) return;
      try {
        if (!pair) {
          if (!/^[0-9a-f]{64}$/.test(data)) throw Error('无效握手');
          const nonce = hex(crypto.getRandomValues(new Uint8Array(32)));
          pair = data + nonce;
          ws.send(JSON.stringify({nonce,proof:await sign('ext:'+pair)}));
        } else if (!s.ready) {
          if (data !== await sign('server:'+pair) || session !== s) throw Error('配对失败');
          clearTimeout(timeout);
          await changeRules({op:'record',url:s.url},s);
          check(s);
          s.ready = true;
          api.runtime.sendMessage({type:'changed'}).catch(()=>{});
          s.timer = setInterval(()=>{if(ws.readyState===1)ws.send('ping')},15000);
          api.action.setBadgeBackgroundColor({color:s.write?'#ad4917':'#096556'});
          api.action.setBadgeText({text:s.write?'RW':'R'});
          resolve();
        } else {
          const msg = JSON.parse(data);
          if(msg.op==='release'){
            ws.send(JSON.stringify({id:msg.id,result:'released'}));
            stop(s);
          } else {
            try {
              if(!s.ready) throw Error('Authorization pending');
              const probe=await send(s,0,'probe',{});
              if(normalize(probe.url)!==s.url) {stop(s,'页面路径已变化');return;}
              const result=await route(s,msg);
              check(s);
              ws.send(JSON.stringify({id:msg.id,result}));
            } catch(e){
              if(ws.readyState===1) ws.send(JSON.stringify({id:msg.id,error:e.message}));
            }
          }
        }
      } catch(e){clearTimeout(timeout);reject(e);stop(s,e.message);}
    };
  });
}
async function handle(m) {
  let {key} = await api.storage.local.get('key');
  if(m.type==='stop') stop(session);
  if(m.type==='pauseVideo' && session)endStream(session);
  if(m.type==='start' && !session){
    const s = session = {activation:0,tabId:m.tabId,write:m.write,shot:m.shot,video:m.video&&m.shot,native:m.native && m.write,extra:m.extra,ports:new Map(),refs:new Map()};
    try {
      const token = m.key || key;
      if(!/^[0-9a-f]{64}$/.test(token)) throw Error('需要 64 位十六进制配对密钥');
      await attach(s,token);
      await api.storage.local.set({key:token});
      key = token;
    } catch(e){stop(s,e.message);}
  }
  return {active:!!session, recording:!!session?.stream, saved:!!key, message:session ?
    (session.ready ? (session.write?'可操作 · ':'只读 · ')+session.origin : '正在连接…') : notice};
}
api.runtime.onMessage.addListener((m,sender,reply)=>{
  if(sender.url===api.runtime.getURL('manage.html')){
    changeRules(m).then(reply).catch(e=>reply({error:e.message}));
    return true;
  }
  if(sender.url!==api.runtime.getURL('popup.html')) return;
  handle(m).then(reply).catch(e=>reply({message:e.message}));
  return true;
});

if(!firefox) api.debugger.onDetach.addListener(({tabId})=>{
  if(session?.tabId===tabId && session.attached) stop(session,'调试连接已断开');
});

function invalidateVisual(s){s.activation++;s.visual=null;s.observation=null;}
api.tabs.onActivated?.addListener(({tabId})=>{
  if(!session)return;
  invalidateVisual(session);
  if(tabId!==session.tabId)endStream(session,'tab switched');
});
api.windows?.onFocusChanged?.addListener(()=>{
  if(session){invalidateVisual(session);endStream(session,'window focus changed');}
});
api.permissions?.onRemoved?.addListener(()=>{if(session)stop(session,'Browser permission changed');});
api.webNavigation?.onCommitted?.addListener(({tabId,frameId})=>{
  const s=session;
  if(!s || tabId!==s.tabId || !s.ports.has(frameId)) return;
  if(frameId===0) return stop(s,'页面已跳转，请重新授权');
  const e=s.ports.get(frameId);
  s.ports.delete(frameId);
  e.pending?.reject(Error('Frame navigated'));
  e.port.disconnect();
});

// Persist top-document rules only. Browser host grants and session capabilities are separate.
function normalize(raw){
  let u;
  try {u=new URL(raw.trim());} catch {throw Error('请输入以 https:// 或 http:// 开头的完整网址');}
  if(!/^https?:$/.test(u.protocol)||u.username||u.password||u.href.length>8192)
    throw Error('仅接受无用户名密码的 HTTP(S) 网址，最长 8192 字符');
  return u.origin+u.pathname;
}
let writes=Promise.resolve();
function changeRules(m,source){
  const job=writes.then(async()=>{
    const {rules=[]}=await api.storage.local.get('rules');
    const now=Date.now();
    const snapshot=()=>({rules,active:session?.ready?session.url:null});
    if(m.op==='list') return snapshot();
    if(m.op==='disconnect'){
      if(session?.url===m.url) stop(session);
      return snapshot();
    }
    if(m.op==='add'||m.op==='record'){
      const url=normalize(m.url);
      const old=rules.find(r=>r.url===url);
      if(m.op==='record'){
        check(source);
        if(old && !old.enabled) throw Error('网址已停用');
      }else if(old) throw Error('该路径已有记录，请直接修改授权状态');
      if(old) old.granted=now;
      else rules.push({url,enabled:m.op==='record'||!!m.enabled,granted:m.op==='record'||m.enabled?now:null,created:now});
    }else if(['set','delete'].includes(m.op)){
      const urls=new Set(m.urls);
      for(let i=rules.length-1;i>=0;i--){
        const row=rules[i];
        if(!urls.has(row.url)) continue;
        if(m.op==='delete') rules.splice(i,1);
        else {
          if(!row.enabled && m.enabled) row.granted=now;
          row.enabled=!!m.enabled;
        }
      }
      if(session && urls.has(session.url) && (!m.enabled||m.op==='delete')) stop(session,'管理页已撤销共享');
    }else throw Error('不支持的操作');
    await api.storage.local.set({rules});
    api.runtime.sendMessage({type:'changed'}).catch(()=>{});
    return snapshot();
  });
  writes=job.catch(()=>{});
  return job;
}
function historyChanged({tabId,frameId,url}){
  const s=session;
  if(frameId||s?.tabId!==tabId||!s.url)return;
  try{
    if(normalize(url)!==s.url)return stop(s,'页面路径已变化，请重新授权');
    invalidateVisual(s);endStream(s,'same-document navigation');
  }catch(e){stop(s,'页面已变化，请重新授权');}
}
api.webNavigation?.onHistoryStateUpdated?.addListener(historyChanged);
api.webNavigation?.onReferenceFragmentUpdated?.addListener(historyChanged);

// One decoded reference per session. All wire coordinates are top-level CSS pixels.
let captureAt=-Infinity,captureQueue=Promise.resolve();
function rateLimitedCapture(run){
  const job=captureQueue.then(run);
  captureQueue=job.catch(()=>{});
  return job;
}
async function capture(s,lossless=false){return rateLimitedCapture(()=>captureUnlocked(s,lossless));}
async function captureUnlocked(s,lossless=false){
  const interval=firefox?100:530;
  const delay=captureAt+interval-performance.now();
  if(delay>0) await new Promise(resolve=>setTimeout(resolve,delay));
  check(s);
  const gen=s.activation;
  const win=await foreground(s);
  const v=await send(s,0,'probe',{});
  if(normalize(v.url)!==s.url) throw Error('Document changed');
  captureAt=performance.now();
  const format=lossless?'png':'jpeg';
  const image=await api.tabs.captureVisibleTab(win,lossless?{format}:{format,quality:85});
  await foreground(s);
  const after=await send(s,0,'probe',{});
  if(gen!==s.activation || !sameGeometry(v,after))
    throw Error('Tab or viewport changed during capture');
  if(!image.startsWith('data:image/'+format+';base64,') || image.length>(lossless?48:12)*1024*1024)
    throw Error('Invalid or oversized capture');
  return {v,format,raw:image.slice(image.indexOf(',')+1),generation:gen,time:Date.now()};
}
function unpack(raw,format='jpeg'){
  const str=atob(raw),bytes=new Uint8Array(str.length);
  for(let i=0;i<str.length;i++)bytes[i]=str.charCodeAt(i);
  return new Blob([bytes],{type:'image/'+format});
}
async function encode(canvas,format){
  const blob=await canvas.convertToBlob({type:'image/'+format,quality:0.85});
  if(blob.type!=='image/'+format)throw Error('Image encoder unavailable');
  const bytes=new Uint8Array(await blob.arrayBuffer());
  let data='';
  for(let i=0;i<bytes.length;i+=24576)data+=btoa(String.fromCharCode(...bytes.subarray(i,i+24576)));
  return data;
}
function changed(prev,next,w,h,limit=8,runs=false){
  const cols=Math.ceil(w/32),rows=Math.ceil(h/32);
  const grid=new Uint8Array(cols*rows);
  for(let y=0;y<h;y+=32)for(let x=0;x<w;x+=32){
    const right=Math.min(w,x+32),bottom=Math.min(h,y+32);
    tile:for(let j=y;j<bottom;j++)for(let k=j*w+x;k<j*w+right;k++){
      if(prev[k]!==next[k]){
        grid[(y>>5)*cols+(x>>5)]=1;
        break tile;
      }
    }
  }
  // Flood fill adjacent tiles. Always absorb overlaps introduced by bounding boxes.
  const boxes=[];
  const cover=(a,b)=>[Math.min(a[0],b[0]),Math.min(a[1],b[1]),Math.max(a[2],b[2]),Math.max(a[3],b[3])];
  const area=a=>(a[2]-a[0])*(a[3]-a[1]);
  function insert(b){
    for(let i=0;i<boxes.length;){
      const a=boxes[i];
      if(a[0]<b[2]&&b[0]<a[2]&&a[1]<b[3]&&b[1]<a[3]){
        b=cover(b,a);boxes.splice(i,1);i=0;
      }else i++;
    }
    boxes.push(b);
  }
  for(let i=0;i<grid.length;i++){
    if(!grid[i]) continue;
    if(runs){
      const x=i%cols,y=Math.floor(i/cols);
      let end=x;
      while(end<cols&&grid[y*cols+end])grid[y*cols+end++]=0;
      const right=Math.min(w,end*32),bottom=Math.min(h,(y+1)*32);
      const last=boxes.find(b=>b[0]===x*32&&b[2]===right&&b[3]===y*32);
      if(last)last[3]=bottom;else boxes.push([x*32,y*32,right,bottom]);
      if(boxes.length>64)return [[0,0,w,h]];
      continue;
    }
    const q=[i];grid[i]=0;
    let l=cols,t=rows,r=0,b=0;
    while(q.length){
      const k=q.pop(),x=k%cols,y=Math.floor(k/cols);
      l=Math.min(l,x);t=Math.min(t,y);r=Math.max(r,x+1);b=Math.max(b,y+1);
      for(let v=Math.max(0,y-1);v<=Math.min(rows-1,y+1);v++)
        for(let u=Math.max(0,x-1);u<=Math.min(cols-1,x+1);u++){
          const n=v*cols+u;
          if(grid[n]){q.push(n);grid[n]=0;}
        }
    }
    insert([l*32,t*32,Math.min(w,r*32),Math.min(h,b*32)]);
    if(boxes.length>64)return [[0,0,w,h]];
  }
  while(boxes.length>limit){
    let best=Infinity,first,last;
    for(let i=0;i<boxes.length;i++)for(let j=i+1;j<boxes.length;j++){
      const a=boxes[i],b=boxes[j],cost=area(cover(a,b))-area(a)-area(b);
      if(cost<best){best=cost;first=i;last=j;}
    }
    const union=cover(boxes[first],boxes[last]);
    boxes.splice(last,1);boxes.splice(first,1);insert(union);
  }
  return boxes.sort((a,b)=>a[1]-b[1]||a[0]-b[0]).map(([x,y,r,b])=>[x,y,r-x,b-y]);
}
// Predict from the immutable previous frame, then code only the unmatched tiles.
// Sparse textured anchors nominate arbitrary integer translations. A hash match
// alone never authorizes a copy. All reused RGBA values must match exactly.
function predict(old,now,w,h){
  const columns=Math.ceil(w/32),rows=Math.ceil(h/32);
  const dirty=new Uint8Array(columns*rows);
  let count=0;
  function equal(x,y,dx,dy){
    const end=Math.min(x+32,w),bottom=Math.min(y+32,h);
    if(x-dx<0||y-dy<0||end-dx>w||bottom-dy>h)return false;
    const delta=dy*w+dx;
    for(let j=y;j<bottom;j++)for(let k=j*w+x;k<j*w+end;k++)
      if(now[k]!==old[k-delta])return false;
    return true;
  }
  for(let y=0;y<h;y+=32)for(let x=0;x<w;x+=32)if(!equal(x,y,0,0)){
    dirty[(y>>5)*columns+(x>>5)]=1;count++;
  }
  const none={predicted:old,copies:[],reuse:0,dirty:count};
  if(count<2||w<8||h<8)return none;
  const slots=new Int32Array(65536),signs=new Int32Array(65536);
  function tag(p,i){
    const a=p[i],b=p[i+7],c=p[i+7*w+2],d=p[i+4*w+5];
    if(a===b&&b===c&&c===d)return 0;
    return Math.imul(a,73856093)^Math.imul(b,19349663)^Math.imul(c,83492791)^Math.imul(d,2654435761);
  }
  for(let y=0;y+7<h;y+=12)for(let x=0;x+7<w;x+=12){
    const i=y*w+x,t=tag(old,i);
    if(!t)continue;
    const b=(t^(t>>>16))&65535;
    if(signs[b]===t){slots[b]=0;continue;}
    signs[b]=t;slots[b]=i+1;
  }
  const votes=new Map();
  for(let tile=0;tile<dirty.length;tile++){
    if(!dirty[tile])continue;
    const tx=(tile%columns)*32,ty=Math.floor(tile/columns)*32;
    for(let y=ty;y<Math.min(ty+32,h-7);y++){
      for(let x=tx;x<Math.min(tx+32,w-7);x++){
        const i=y*w+x,t=tag(now,i);
        if(!t)continue;
        const b=(t^(t>>>16))&65535,j=slots[b]-1;
        if(j<0||signs[b]!==t||i===j)continue;
        const dx=x-j%w,dy=y-Math.floor(j/w),key=(dy+h)*2*w+dx+w;
        const prev=votes.get(key);
        if(prev)prev.n++;
        else if(votes.size<4096)votes.set(key,{dx,dy,n:1});
      }
    }
  }
  const candidates=[...votes.values()].sort((a,b)=>b.n-a.n).slice(0,12);
  if(!candidates.length)return none;
  const labels=new Uint8Array(dirty.length);
  for(let t=0;t<dirty.length;t++){
    if(!dirty[t])continue;
    const x=t%columns*32,y=Math.floor(t/columns)*32;
    for(let i=0;i<candidates.length;i++){
      const {dx,dy}=candidates[i];
      if(equal(x,y,dx,dy)){labels[t]=i+1;break;}
    }
  }
  const blocks=[];
  let above=new Map();
  for(let r=0;r<rows;r++){
    const line=new Map();
    for(let c=0;c<columns;){
      const label=labels[r*columns+c];
      if(!label){c++;continue;}
      let end=c+1;
      while(end<columns&&labels[r*columns+end]===label)end++;
      const key=[c,end,label].join('/');
      let block=above.get(key);
      if(!block){
        const {dx,dy}=candidates[label-1];
        block={src:[32*c-dx,32*r-dy],dst:[32*c,32*r,Math.min(w,end*32)-32*c,0]};
        blocks.push(block);
      }
      block.dst[3]+=Math.min(32,h-32*r);
      line.set(key,block);c=end;
    }
    above=line;
  }
  const area=b=>b.dst[2]*b.dst[3];
  const copies=blocks.sort((a,b)=>area(b)-area(a)).slice(0,64);
  if(!copies.length)return none;
  const predicted=old.slice();
  let reuse=0;
  for(const {src:[sx,sy],dst:[x,y,rw,rh]} of copies){
    for(let j=0;j<rh;j++){
      const start=(sy+j)*w+sx;
      predicted.set(old.subarray(start,start+rw),(y+j)*w+x);
    }
    reuse+=rw*rh;
  }
  return {predicted,copies,reuse,dirty:count};
}
function frameMode(valid,prev,a,area,total,reuse=0){
  if(!valid)return 'reset';
  if(!area&&!reuse)return 'static';
  if(a.key_mode!=='adaptive' && prev.depth+1>=a.key_interval)return 'interval';
  if(a.key_mode!=='fixed' && area/total>=a.scene_threshold)return 'scene';
  return 'delta';
}
function sameGeometry(a,b){
  return ['url','width','height','pixelRatio','visualScale','visualOffsetX','visualOffsetY','visualWidth','visualHeight'].every(k=>a[k]===b[k]);
}
function validateCaptureGeometry(v,bw,bh,videoTrack=null){
  const values=[v.width,v.height,v.pixelRatio,v.visualScale,v.visualOffsetX,v.visualOffsetY,v.visualWidth,v.visualHeight,bw,bh];
  if(!values.every(Number.isFinite)||v.width<=0||v.height<=0||v.pixelRatio<=0||v.visualWidth<=0||v.visualHeight<=0||bw<=0||bh<=0)
    throw Error('Untrusted capture geometry; use a normal foreground viewport');
  if(Math.abs(v.visualScale-1)>.002||Math.abs(v.visualOffsetX)>.5||Math.abs(v.visualOffsetY)>.5)
    throw Error('Pinch/offset visual viewport is not supported for guarded canvas');
  // A physical bitmap should cover the entire layout viewport. Allow at most
  // two bitmap pixels of quantization per dimension, not arbitrary stretch/crop.
  const tolerance=2;
  if(Math.abs(bw*v.height-bh*v.width)>tolerance*Math.max(v.width,v.height))
    throw Error('Capture aspect mismatch: bitmap '+bw+'x'+bh+', CSS '+v.width+'x'+v.height);
  if(videoTrack){
    const [tw,th]=videoTrack;
    if(!(Number.isFinite(tw)&&Number.isFinite(th)&&tw>0&&th>0&&Math.abs(bw-tw)<=tolerance&&Math.abs(bh-th)<=tolerance))
      throw Error('Video track geometry cannot be verified');
  }else if(Math.abs(bw-v.width*v.pixelRatio)>tolerance||Math.abs(bh-v.height*v.pixelRatio)>tolerance){
    throw Error('Capture pixel scale mismatch: bitmap '+bw+'x'+bh+', CSS '+v.width+'x'+v.height+' @ DPR '+v.pixelRatio+'; reset viewport emulation');
  }
}
function videoTargetSize(view){
  const w=view.width*view.pixelRatio,h=view.height*view.pixelRatio;
  if(!Number.isFinite(w)||!Number.isFinite(h)||w<2||h<2)throw Error('Untrusted tab size for video capture');
  const scale=Math.min(1,Math.sqrt(8500000/(w*h)));
  // Even upper bounds fit YUV encoders and preserve the tab's physical aspect.
  // Do not impose a fixed preferred viewport size on Chromium.
  return {maxWidth:Math.max(2,Math.floor(w*scale/2)*2),maxHeight:Math.max(2,Math.floor(h*scale/2)*2)};
}
function freshTimestamp(time,limit){
  const age=Date.now()-time;
  return Number.isFinite(age)&&age>=0&&age<=limit;
}
function measureVisual(s,a,signature,frame,sample){
  const settings=[signature,a.stable_ms??500,a.change_threshold??.002].join('/');
  if(s.observation?.settings!==settings)s.observation={settings,cadence:new VisualCadence.Cadence({
    fps:8,min_fps:1,stable_ms:a.stable_ms??500,change_threshold:a.change_threshold??.002})};
  const id=frame.stream?frame.stream+':'+frame.sequence:crypto.randomUUID();
  const q=s.observation.cadence.observe(sample,frame.time??Date.now(),signature,id);
  if(frame.stream&&!freshTimestamp(frame.time,2200))return {stable:false,stable_for_ms:0,changed_ratio:null,observations:q.samples};
  return {stable:q.stable,stable_for_ms:q.stable_for_ms,changed_ratio:q.changed_ratio,observations:q.samples};
}
async function prepareVisual(s,a,options={}){
  const generation=s.activation;
  const frame=a.source==='snapshot'?await capture(s,a.motion):await pullFrame(s,a,options);
  if(!frame)return null;
  check(s);
  if(generation!==s.activation||frame.generation!==undefined&&frame.generation!==generation)throw Error('View changed');
  const {v,raw}=frame;
  const [x,y,width,height]=a.region||[0,0,v.width,v.height];
  if(width<=0||height<=0||x<0||y<0||x+width>v.width||y+height>v.height)
    throw Error('Region must fit inside the top-level CSS viewport');
  const format=a.motion?'png':'jpeg';
  const geometry=a.canvas_protocol===1?[v.pixelRatio,v.visualScale,v.visualOffsetX,v.visualOffsetY,v.visualWidth,v.visualHeight,frame.videoTrack||null]:null;
  const config=JSON.stringify([generation,v.url,v.width,v.height,a.region,a.max_width,format,frame.stream||'',a.canvas_protocol||0,geometry]);
  const stamp={source:a.source,sequence:frame.sequence,age_ms:frame.age};
  const previous=s.visual;
  if(!options.skipObservation&&previous?.id===a.base&&previous.config===config&&previous.raw===raw&&previous.sample){
    const [w,h]=previous.meta.size;
    return {frame,generation,v,raw,x,y,width,height,w,h,canvas:null,pixels:previous.pixels,signature:previous.signature,
      config,stamp,format,original:false,sample:previous.sample,stability:measureVisual(s,a,previous.signature,frame,previous.sample)};
  }
  const bitmap=await createImageBitmap(unpack(raw,frame.format));
  let w,h,canvas,ctx,signature,original;
  try{
    if(a.canvas_protocol===1)validateCaptureGeometry(v,bitmap.width,bitmap.height,frame.videoTrack);
    const sx=bitmap.width/v.width,sy=bitmap.height/v.height;
    const scale=Math.min(sx,sy,a.max_width/width,2160/height,Math.sqrt((a.motion?2200000:4000000)/(width*height)));
    w=Math.max(1,Math.round(width*scale));h=Math.max(1,Math.round(height*scale));
    const cap=a.motion?2200000:4000000;
    if(w*h>cap)h=Math.max(1,Math.floor(cap/w));
    canvas=new OffscreenCanvas(w,h);
    ctx=canvas.getContext('2d',{alpha:false,willReadFrequently:true});
    signature=[config,bitmap.width,bitmap.height,w,h].join('/');
    // Negotiated PNG must be encoded from the same opaque canvas which is hashed.
    original=!a.canvas_protocol&&!a.region&&w===bitmap.width&&h===bitmap.height&&format===frame.format;
    ctx.drawImage(bitmap,x*sx,y*sy,width*sx,height*sy,0,0,w,h);
  }finally{bitmap.close();}
  check(s);
  if(generation!==s.activation||frame.stream&&s.stream?.id!==frame.stream)throw Error('View changed');
  const pixels=new Uint32Array(ctx.getImageData(0,0,w,h).data.buffer);
  const sample=options.skipObservation?null:VisualCadence.sample(canvas);
  const stability=sample?measureVisual(s,a,signature,frame,sample):{};
  return {frame,generation,v,raw,x,y,width,height,w,h,canvas,signature,config,stamp,format,original,pixels,sample,stability};
}
function samePixels(a,b){
  if(a===b)return true;
  if(!a||a.length!==b.length)return false;
  for(let i=0;i<a.length;i++)if(a[i]!==b[i])return false;
  return true;
}
async function rasterHash(pixels){
  const bytes=new Uint8Array(pixels.buffer,pixels.byteOffset,pixels.byteLength);
  const rgb=new Uint8Array(pixels.length*3);
  for(let i=0,j=0;i<bytes.length;i+=4,j+=3){
    rgb[j]=bytes[i];rgb[j+1]=bytes[i+1];rgb[j+2]=bytes[i+2];
    if(bytes[i+3]!==255)throw Error('Nonopaque visual frame');
  }
  return hex(new Uint8Array(await crypto.subtle.digest('SHA-256',rgb)));
}
async function visual(s,a,candidate=null,timedOut=false){
  const c=candidate||await prepareVisual(s,a);
  const {frame,generation,v,raw,x,y,width,height,w,h,canvas,signature,config,stamp,format,original,pixels,sample,stability}=c;
  check(s);
  if(generation!==s.activation||frame.stream&&s.stream?.id!==frame.stream)throw Error('View changed');
  const prev=s.visual;
  const valid=prev&&prev.id===a.base&&signature===prev.signature;
  const view_id=prev?.signature===signature?prev.meta.view_id:crypto.randomUUID();
  const meta={viewport:[v.width,v.height],region:[x,y,width,height],size:[w,h],capture_b64:raw.length,format,...stamp,
    ...stability,stable_wait_timed_out:timedOut};
  if(a.canvas_protocol===1)Object.assign(meta,{visual_protocol:1,view_id});
  const unchanged=()=>{
    // No cached geometry/permission is reusable after an intervening action; a new observation restores freshness.
    prev.observedAt=frame.time??Date.now();
    return {...meta,...(a.canvas_protocol===1?{pixel_sha256:prev.meta.pixel_sha256}:{}),
      kind:'unchanged',frame:prev.id,base:prev.id,delta_payload_ratio:0};
  };
  if(valid&&samePixels(prev.pixels,pixels))return unchanged();
  if(!canvas)throw Error('Visual reference invalidated; observe again');
  const full=[0,0,w,h];
  const prediction=valid&&a.motion?predict(prev.pixels,pixels,w,h):{copies:[],reuse:0};
  let rects=valid?changed(prediction.predicted||prev.pixels,pixels,w,h,a.max_patches,a.motion):[full];
  const area=rects.reduce((n,r)=>n+r[2]*r[3],0);
  let mode=frameMode(valid,prev,a,area,w*h,prediction.reuse);
  if(mode==='static')return unchanged();
  let images=[],kind='full';
  if(mode==='delta'){
    for(const [l,t,rw,rh] of rects){
      const cut=new OffscreenCanvas(rw,rh);
      cut.getContext('2d',{alpha:false}).drawImage(canvas,l,t,rw,rh,0,0,rw,rh);
      images.push(await encode(cut,format));
      check(s);
    }
    const cost=images.reduce((n,data)=>n+data.length+160,0)+prediction.copies.length*64;
    if(cost<(a.canvas_protocol===1?6.9*1024*1024:12*1024*1024)&&(a.key_mode==='fixed'||cost<raw.length))
      kind=prediction.copies.length?'motion':images.length===1?'patch':'patches';
    else mode='cost';
  }
  if(kind==='full'){
    rects=[full];images=[original?raw:await encode(canvas,format)];
  }
  const payload=images.reduce((n,data)=>n+data.length,0);
  // PNG payload budget matches the negotiated Harness receive limit. Never advance on failure.
  if(a.canvas_protocol===1&&images.reduce((n,data)=>n+Math.floor(data.length*3/4)-(data.endsWith('==')?2:data.endsWith('=')?1:0),0)>5*1024*1024)
    throw Error('Canvas payload exceeds 5 MiB; lower max_width or choose a region');
  if(a.canvas_protocol===1)meta.pixel_sha256=await rasterHash(pixels);
  await foreground(s);
  check(s);
  if(generation!==s.activation||(frame.stream&&s.stream?.id!==frame.stream))throw Error('View changed');
  const id=crypto.randomUUID(),depth=kind==='full'?0:prev.depth+1;
  s.visual={id,signature,pixels,config,meta,depth,observedAt:frame.time??Date.now(),generation,stream:frame.stream,
    raw:raw.length<=1048576?raw:null,sample,args:{...a,source:frame.stream?'latest':'snapshot',wait_ms:0,wait_stable_ms:0}};
  const patches=rects.map((rect,index)=>({index,rect,css:[
    x+rect[0]*width/w,y+rect[1]*height/h,rect[2]*width/w,rect[3]*height/h]}));
  const result={...meta,frame:id,kind,base:kind==='full'?null:prev.id,images,depth,
    reason:mode,residual_ratio:area/(w*h),delta_payload_ratio:raw.length?payload/raw.length:0};
  if(kind==='motion')Object.assign(result,{copies:prediction.copies,reused_pixels:prediction.reuse,patches});
  else if(patches.length>1)result.patches=patches;
  else Object.assign(result,{rect:patches[0].rect,css:patches[0].css});
  return result;
}
// Visual-derived coordinates are observations, not DOM references or permission grants.
async function verifyVisual(s,a,includeImage){
  if(!s.shot)throw Error('Screenshot permission required');
  const prev=s.visual;
  if(!prev||prev.meta.visual_protocol!==1||prev.id!==a.frame||prev.meta.view_id!==a.view_id||
    prev.generation!==s.activation||!freshTimestamp(prev.observedAt,10000)||
    prev.stream&&s.stream?.id!==prev.stream)
    throw Error('Stale visual frame; observe again');
  const verificationStarted=Date.now();
  await foreground(s);
  const c=await prepareVisual(s,{...prev.args,source:prev.stream?'next':'snapshot'},
    {skipObservation:true,...(prev.stream?{freshAfter:verificationStarted}:{})});
  if(s.visual!==prev||c.signature!==prev.signature||!samePixels(c.pixels,prev.pixels)||
    !freshTimestamp(c.frame.time,2000))
    throw Error('Visual frame changed or stale; observe again');
  const result={frame:prev.id,view_id:prev.meta.view_id,size:prev.meta.size,region:prev.meta.region,
    viewport:prev.meta.viewport,pixel_sha256:prev.meta.pixel_sha256,valid_for_ms:Math.max(0,10000-(Date.now()-prev.observedAt))};
  if(includeImage){
    result.image=await encode(c.canvas,'png');
    if(result.image.length>7*1024*1024)throw Error('OCR image exceeds limit; choose a smaller region');
  }
  await foreground(s);check(s);
  if(s.visual!==prev||s.activation!==prev.generation||!freshTimestamp(prev.observedAt,10000)||
    prev.stream&&s.stream?.id!==prev.stream)throw Error('Visual frame changed or stale; observe again');
  result.valid_for_ms=Math.max(0,10000-(Date.now()-prev.observedAt));
  return result;
}
// A single capture serves all pixel probes in one evaluation. Never mutate the visual reference here.
async function sample(s,conditions){
  if(!s.shot)throw Error('Screenshot permission required');
  const {v,raw}=await capture(s);
  const bmp=await createImageBitmap(unpack(raw));
  try{
    try{validateCaptureGeometry(v,bmp.width,bmp.height);}
    catch(e){return {blocked:'capture geometry: '+e.message,index:conditions[0].index};}
    const surface=new OffscreenCanvas(33,33);
    const ctx=surface.getContext('2d',{willReadFrequently:true});
    ctx.imageSmoothingEnabled=false;
    for(const c of conditions){
      const {x,y,radius:r,rgb,tolerance,fraction}=c,n=2*r+1;
      if(x-r<0||y-r<0||x+r>=v.width||y+r>=v.height)
        return {blocked:'sample outside viewport',index:c.index};
      const sx=bmp.width/v.width,sy=bmp.height/v.height;
      ctx.drawImage(bmp,(x-r)*sx,(y-r)*sy,n*sx,n*sy,0,0,n,n);
      const bytes=ctx.getImageData(0,0,n,n).data;
      let count=0;
      for(let j=0;j<bytes.length;j+=4){
        if(rgb.every((val,k)=>Math.abs(bytes[j+k]-val)<=tolerance))count++;
      }
      if(count/(n*n)<fraction)return {blocked:'pixel',index:c.index};
    }
    return {ok:true,geometry:v};
  }finally{bmp.close();}
}
async function guard(s,a,post=false){
  const checks=post?a.after:a.when;
  if(!Array.isArray(checks)||!checks.length||checks.length>8)throw Error('Invalid conditions');
  const groups=new Map(),pixels=[];
  checks.forEach((raw,index)=>{
    const c={...raw,index};
    if(c.kind==='pixel')pixels.push(c);
    else{
      const frame=c.frame||0;
      if(!groups.has(frame))groups.set(frame,[]);
      groups.get(frame).push(c);
    }
  });
  const deadline=performance.now()+(post?a.after_ms:a.wait_ms);
  const generation=s.activation;
  while(true){
    await foreground(s);
    let result=pixels.length?await sample(s,pixels):{ok:true};
    const shot=result;
    if(result.ok)for(const [frame,list] of groups){
      result=await send(s,frame,'conditions',{list,x:a.x,y:a.y});
      if(!result.ok)break;
    }
    await foreground(s);
    const v=await send(s,0,'probe',{native:true});
    check(s);
    if(generation!==s.activation||normalize(v.url)!==s.url)throw Error('Tab or document changed');
    if(shot.geometry&&!sameGeometry(shot.geometry,v))throw Error('Capture geometry changed before input');
    if(!post && a.action!=='key' && (a.x>=v.width||a.y>=v.height||
        (a.action==='drag'&&(a.end_x>=v.width||a.end_y>=v.height))))throw Error('Outside viewport');
    if(result.ok||performance.now()>=deadline)return result;
    await new Promise(resolve=>setTimeout(resolve,Math.min(80,Math.max(0,deadline-performance.now()))));
  }
}

function media(m){return api.runtime.sendMessage({target:'video',...m}).then(r=>{
  if(!r||r.error)throw Error(r?.error||'Video source closed');
  return r;
});}
function endStream(s,why='stopped'){
  const st=s.stream;
  if(!st)return;
  s.stream=null;s.visual=null;s.observation=null;s.endReason=why;
  clearTimeout(st.timer);clearTimeout(st.expiry);
  st.latest=null;
  api.runtime.sendMessage({type:'changed'}).catch(()=>{});
  if(st.backend==='tabCapture')media({op:'stop',id:st.id}).catch(()=>{});
  api.action.setBadgeText({text:session===s?(s.write?'RW':'R'):''});
}
function live(s,st){
  check(s);
  if(s.stream!==st||Date.now()>=st.until)throw Error('Stream expired or stopped');
}
async function sourceInfo(s,st){
  try{
    live(s,st);
    const win=await foreground(s);
    const tab=await api.tabs.get(s.tabId);
    if(!tab.active||tab.windowId!==win||normalize(tab.url)!==s.url||tab.discarded)
      throw Error('Capture target changed');
    if(st.geometry&&(st.geometry.width!==tab.width||st.geometry.height!==tab.height||st.geometry.win!==win))
      throw Error('Capture geometry changed; restart video capture');
    live(s,st);
    return {win,url:tab.url,width:tab.width,height:tab.height};
  }catch(e){if(s.stream===st)endStream(s,'capture target changed');throw e;}
}
async function tick(s,st){
  const start=performance.now();
  const gen=s.activation;
  const sample=await rateLimitedCapture(async()=>{
    let v=await sourceInfo(s,st);
    const gap=captureAt+(firefox?100:530)-performance.now();
    if(gap>0)await new Promise(resolve=>setTimeout(resolve,gap));
    live(s,st);v=await sourceInfo(s,st);
    const view=await send(s,0,'probe',{});
    live(s,st);captureAt=performance.now();
    const capture_started_at=Date.now();
    const image=await api.tabs.captureVisibleTab(v.win,{format:'png'});
    const next=await sourceInfo(s,st);
    const after=await send(s,0,'probe',{});
    if(gen!==s.activation||v.url!==next.url||v.width!==next.width||v.height!==next.height||!sameGeometry(view,after))
      throw Error('Capture changed');
    if(!image.startsWith('data:image/png;base64,')||image.length>48*1024*1024)
      throw Error('Video sample too large');
    return {raw:image.slice(image.indexOf(',')+1),time:Date.now(),capture_started_at,v,view};
  });
  const bitmap=await createImageBitmap(unpack(sample.raw,'png'));
  let bytes;
  try{if(bitmap.width*bitmap.height>8500000)throw Error('Unsupported video size');
    bytes=VisualCadence.sample(bitmap);
  }finally{bitmap.close();}
  live(s,st);await sourceInfo(s,st);
  if(gen!==s.activation)throw Error('Capture changed');
  if(st.latest&&st.lastPulled!==st.latest.sequence)st.cadence.overwritten++;
  sample.sequence=++st.seq;
  st.cadence.observe(bytes,sample.time,JSON.stringify(sample.v),sample.sequence);
  st.latest=sample;
  st.timer=setTimeout(()=>tick(s,st).catch(e=>{
    if(s.stream===st)endStream(s,e.message);
  }),Math.max(15,1000/st.cadence.fps-(performance.now()-start)));
}
async function streamControl(s,a){
  if(a.action==='stop')endStream(s);
  if(a.action==='start'){
    if(!s.shot||!s.video)throw Error('Enable screenshot and continuous capture in the popup first');
    if(s.stream)throw Error('Stop the current stream before starting another');
    await foreground(s);
    const useVideo=!firefox && a.backend!=='sample';
    if(firefox&&a.backend==='video')throw Error('Tab video unavailable; use sample');
    s.visual=null;s.observation=null;
    const fps=Math.min(a.fps,useVideo?30:firefox?8:1);
    const options={fps,min_fps:Math.min(a.min_fps??1,fps),adaptive:!!a.adaptive,
      stable_ms:a.stable_ms??500,change_threshold:a.change_threshold??.002};
    const st=s.stream={id:crypto.randomUUID(),seq:0,until:Date.now()+a.ttl_s*1000,
      backend:useVideo?'tabCapture':'sample',fps,cadence:new VisualCadence.Cadence(options)};
    st.expiry=setTimeout(()=>{if(s.stream===st)endStream(s,'expired');},a.ttl_s*1000);
    try{
      if(useVideo){
        st.geometry=await sourceInfo(s,st);
        st.viewport=await send(s,0,'probe',{});
        if(!(await api.runtime.getContexts({contextTypes:['OFFSCREEN_DOCUMENT']})).length)
          await api.offscreen.createDocument({url:'video.html',reasons:['USER_MEDIA'],justification:'Read the shared tab video on request, with no audio'});
        live(s,st);
        const streamId=await api.tabCapture.getMediaStreamId({targetTabId:s.tabId});
        live(s,st);
        await media({op:'start',id:st.id,streamId,until:st.until,...videoTargetSize(st.viewport),...options});
      }else await tick(s,st);
      live(s,st);
      api.action.setBadgeText({text:'REC'});
      api.runtime.sendMessage({type:'changed'}).catch(()=>{});
    }catch(e){if(s.stream===st)endStream(s,e.message);throw e;}
  }
  const st=s.stream;
  if(!st)return {running:false,reason:s.endReason||'not started'};
  let info;
  try{
    await sourceInfo(s,st);
    info=st.backend==='sample'?{...st.latest,...st.cadence.status()}:await media({op:'status',id:st.id});
    live(s,st);
  }catch(e){if(st===s.stream)endStream(s,e.message);throw e;}
  const {target_fps,stable,stable_for_ms,changed_ratio,samples,overwritten,observed_fps}=info;
  const fresh=freshTimestamp(info.time,2200);
  return {running:true,backend:st.backend,fps_cap:st.fps,target_fps,stable:fresh&&stable,
    stable_for_ms:fresh?stable_for_ms:0,changed_ratio:fresh?changed_ratio:null,
    samples,overwritten,observed_fps,sequence:info.sequence,age_ms:Date.now()-info.time,
    expires_ms:Math.max(0,st.until-Date.now())};
}
function freshSample(info,min,freshAfter,video){
  return !!info&&info.sequence>min&&(freshAfter==null||
    (Number.isFinite(info.capture_started_at)&&info.capture_started_at>freshAfter&&
      (!video||Number.isFinite(info.source_presented_at)&&info.source_presented_at>freshAfter)));
}
async function pullFrame(s,a,options={}){
  const st=s.stream;
  if(!st)throw Error('Start browser_stream first');
  const generation=s.activation;
  const current=()=>st.backend==='sample'?st.latest:media({op:'status',id:st.id});
  const min=options.after??(a.source==='next'?(await current()).sequence:-1);
  const deadline=performance.now()+Math.min(2200,options.wait??2200);
  const video=st.backend==='tabCapture';
  while(true){
    live(s,st);
    const info=await current();
    if(freshSample(info,min,options.freshAfter,video))break;
    if(performance.now()>=deadline){
      if(options.allowTimeout)return null;
      throw Error(options.freshAfter==null?'No newer frame; try latest':'No newly captured visual frame; observe a fresh snapshot');
    }
    await new Promise(resolve=>setTimeout(resolve,Math.min(30,Math.max(0,deadline-performance.now()))));
  }
  const before=await sourceInfo(s,st);
  const v=await send(s,0,'probe',{});
  const f=st.backend==='sample'?st.latest:await media({op:'pull',id:st.id});
  if(!freshSample(f,min,options.freshAfter,video))throw Error('Stream returned stale sample');
  if(st.backend==='sample')st.lastPulled=f.sequence;
  const now=await sourceInfo(s,st);
  const after=await send(s,0,'probe',{});
  live(s,st);
  if(generation!==s.activation||v.url!==now.url||!sameGeometry(v,after)||
    before.width!==now.width||before.height!==now.height||
    (f.v&&(f.v.url!==now.url||f.v.width!==now.width||f.v.height!==now.height))||
    (f.view&&!sameGeometry(f.view,v))||(st.viewport&&!sameGeometry(st.viewport,v))){
    if(st.backend==='tabCapture')endStream(s,'geometry changed');
    throw Error('Stale geometry; request another frame (restart video after resize)');
  }
  if(typeof f.raw!=='string'||f.raw.length>48*1024*1024)throw Error('Invalid stream sample');
  return {v,raw:f.raw,format:'png',stream:st.id,sequence:f.sequence,age:Date.now()-f.time,time:f.time,generation,
    videoTrack:st.backend==='tabCapture'?[f.track_width,f.track_height]:null};
}
if(!firefox)api.runtime.onMessage.addListener((m,sender)=>{
  if(sender.url===api.runtime.getURL('video.html')&&m.type==='ended'&&session?.stream?.id===m.id)
    endStream(session,'video ended');
});
