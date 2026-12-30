// Minimal Chrome API adapter for the real worker and page script.
const {JSDOM}=require('jsdom'), fs=require('fs'), vm=require('vm');
const {window:w}=new JSDOM(`<input placeholder="search"><input type=password value="DO_NOT_SEND"><select><option>A</option><option>B</option></select><button onclick="this.textContent='done'">Go</button>`,{url:'http://127.0.0.1/fixture',runScripts:'dangerously'});
w.HTMLElement.prototype.checkVisibility=()=>true;
w.HTMLElement.prototype.getClientRects=()=>[{}];
Object.defineProperty(w.HTMLElement.prototype,'innerText',{get(){return this.textContent}});
w.scrollBy=({top})=>w.scrollY+=top;
const event=()=>({addListener(fn){this.fn=fn},fire(...a){this.fn?.(...a)}});
const runtime={onMessage:event(),onConnect:event(),getURL:x=>x,sendMessage:async()=>{}};
let storage={};const log=[];
w.document.hasFocus=()=>true;global.chrome=w.chrome={runtime,debugger:{onDetach:event(),async attach(){},async detach(){},async sendCommand(t,k,v){log.push([k,v.type])}},storage:{local:{get:async()=>structuredClone(storage),set:async x=>Object.assign(storage,x),setAccessLevel(){}}},
 action:{setBadgeText(){},setBadgeBackgroundColor(){}},
 scripting:{executeScript:async()=>[{result:w.eval(fs.readFileSync('extension/page.js','utf8'))}]},
 tabs:{query:async()=>[{id:1,windowId:2}],captureVisibleTab:async()=>'data:image/jpeg;base64,/9j/2Q==',connect(){
   const a={onMessage:event(),onDisconnect:event()},b={onMessage:event(),onDisconnect:event()};
   a.postMessage=x=>{b.onMessage.fire(x)};
   b.postMessage=x=>{a.onMessage.fire(x)};
   a.disconnect=()=>b.onDisconnect.fire();
   b.disconnect=()=>a.onDisconnect.fire();
   b.name='tabbridge'; runtime.onConnect.fire(b);
   return a;
 }}};
global.WebSocket=class extends require('ws'){constructor(url){super(url,{origin:'chrome-extension://'+'a'.repeat(32)})}};
vm.runInThisContext(fs.readFileSync('extension/cadence.js','utf8'));
vm.runInThisContext(fs.readFileSync('extension/worker.js','utf8'));
// Model the v2.4 extension's exact dispatch boundary: unknown dedicated ops are
// forwarded to the page (which rejects without a DOM ref), but a plain mouse
// operation ignores fields it did not know about.
let legacy=false;
const modernRoute=route;
route=async(s,m)=>{
 if(legacy&&(m.op==='visual_mouse'||m.op==='visual_verify'))return send(s,0,m.op,m.args);
 if(legacy&&(m.op==='mouse'||m.op==='verify')){
   const args={...m.args};delete args.visual_frame;delete args.view_id;
   return modernRoute(s,{...m,args});
 }
 return modernRoute(s,m);
};

require('readline').createInterface({input:process.stdin}).on('line',async line=>{
 const m=JSON.parse(line);
 if(m.type==='legacy')legacy=!!m.enabled;
 if(m.type==='reload') w.dispatchEvent(new w.Event('pagehide'));
 if(m.type==='change') w.document.querySelector('button').textContent='changed';
 const result=m.op?await changeRules(m):await handle({...m,tabId:1});
 console.log(JSON.stringify({...result,log,input:w.document.querySelector('input').value,select:w.document.querySelector('select').value,button:w.document.querySelector('button').textContent}));
});
