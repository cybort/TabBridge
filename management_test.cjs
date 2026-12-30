// Run with Node.js 22+ and jsdom 26. The page and background policy are unmodified.
const {JSDOM}=require('jsdom'),fs=require('fs'),vm=require('vm'),assert=require('node:assert/strict');
const {window:w}=new JSDOM(fs.readFileSync('extension/manage.html','utf8'),{runScripts:'outside-only',url:'https://fixture.invalid/'});
const db={};
const listeners=[];
const event={addListener(){}};
global.chrome={runtime:{getURL:x=>x,onMessage:{addListener:f=>listeners.push(f)},sendMessage:async()=>{}},
 tabs:{},debugger:{onDetach:event},storage:{local:{get:async()=>structuredClone(db),set:async x=>Object.assign(db,x)}}};
vm.runInThisContext(fs.readFileSync('extension/worker.js','utf8'));
w.chrome={runtime:{onMessage:event,sendMessage:m=>new Promise(resolve=>{for(const listener of listeners)listener(m,{url:'manage.html'},resolve)})}};
w.HTMLDialogElement.prototype.showModal=function(){this.open=true;};
w.HTMLDialogElement.prototype.close=function(){this.open=false;};
w.confirm=()=>true;
const $=id=>w.document.getElementById(id),boxes=()=>Array.from(w.document.querySelectorAll('.row input'));
const tick=()=>new Promise(r=>setTimeout(r,10));
const set=(id,v)=>{$(id).value=v;$(id).dispatchEvent(new w.Event(id==='query'?'input':'change'));};
async function add(url){
  $('add').click();$('url').value=url;$('form').requestSubmit();await tick();
}
(async()=>{
  w.eval(fs.readFileSync('extension/manage.js','utf8'));await tick();
  for(const u of ['https://a.example/b','https://a.example/a?q=x#hash','https://b.example/c','https://b.example/d'])await add(u);
  assert.equal(boxes().length,4);
  assert.equal(db.rules[1].url,'https://a.example/a');
  await add('https://a.example/a?dup');assert.match($('error').textContent,/已有/);$('cancel').click();
  await assert.rejects(changeRules({op:'add',url:'javascript:alert(1)'}));
  set('sort','az');set('group','site');
  assert.equal(w.document.querySelector('.address').title,'https://a.example/a');
  boxes()[0].click();
  const grp=w.document.querySelector('.group input');
  assert.ok(grp.indeterminate && $('all').indeterminate);
  grp.click();assert.equal(boxes().filter(x=>x.checked).length,2);
  $('invert').click();assert.ok(boxes()[3].checked);
  $('clear').click();boxes()[0].click();
  boxes()[2].dispatchEvent(new w.MouseEvent('click',{shiftKey:true,bubbles:true}));
  assert.equal(boxes().filter(x=>x.checked).length,3);
  set('query','b.example');$('all').click();$('deny').click();await tick();
  assert.equal(db.rules.filter(x=>!x.enabled).length,2);
  set('query','');set('filter','off');assert.equal(boxes().length,2);
  $('all').click();$('allow').click();await tick();assert.equal(boxes().length,0);
  set('filter','all');set('group','day');assert.equal(w.document.querySelectorAll('.group').length,1);
  w.document.querySelector('.toggle').click();await tick();assert.equal(db.rules.filter(x=>!x.enabled).length,1);
  boxes()[0].click();$('remove').click();await tick();assert.equal(db.rules.length,3);
  console.log('PASS management UI, permissions, URL normalization, filters, group state, Shift, bulk edits');w.close();
})().catch(e=>{console.error(e);process.exit(1);});
