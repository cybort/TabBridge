const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const src=fs.readFileSync('extension/worker.js','utf8');
const {predict,changed,frameMode}=vm.runInThisContext(src.slice(src.indexOf('function changed('),src.indexOf('async function visual('))+';({predict,changed,frameMode})');
let seed=123;
const rand=()=>seed=(Math.imul(1664525,seed)+1013904223)>>>0;
function verify(w,h,ops,random=false){
  const prev=Uint32Array.from({length:w*h},()=>rand()|0xff000000),next=prev.slice();
  for(const [x,y,rw,rh,dx,dy] of ops){
    for(let j=y;j<y+rh;j++){
      const pos=(j-dy)*w+x-dx;
      next.set(prev.subarray(pos,pos+rw),j*w+x);
    }
  }
  if(random)for(let i=0;i<23;i++)next[rand()%next.length]=rand();
  const start=performance.now();
  const {copies,predicted,reuse}=predict(prev,next,w,h);
  const residuals=changed(predicted,next,w,h,8,true);
  const ms=performance.now()-start;
  const restored=prev.slice();
  for(const {src:[sx,sy],dst:[x,y,rw,rh]} of copies)
    for(let j=0;j<rh;j++)restored.set(prev.subarray((sy+j)*w+sx,(sy+j)*w+sx+rw),(j+y)*w+x);
  assert.deepEqual(restored,predicted);
  for(const [x,y,rw,rh] of residuals)
    for(let j=y;j<y+rh;j++)restored.set(next.subarray(j*w+x,j*w+x+rw),j*w+x);
  assert.deepEqual(restored,next);
  if(!random){
    console.log('COPY',ops,'pixels',reuse,'residuals',residuals,'ms',ms.toFixed(2));
    assert(reuse>0);
  }
}
verify(1280,720,[[13,19,1267,701,13,19]]);
verify(1280,720,[[0,0,1280,647,0,-73]]);
verify(1280,720,[[32,32,448,320,-317,-23],[704,352,480,320,133,59]]);
for(let n=0;n<50;n++)verify(360+n,244,[[60,60,240,140,rand()%110-55,rand()%110-55]],true);
const args={key_interval:4,scene_threshold:0.6};
for(const key_mode of ['fixed','adaptive','hybrid']){
  const decide=(depth,area)=>frameMode(true,{depth},{key_mode,...args},area,100);
  assert.equal(decide(3,0),'static');
  assert.equal(decide(3,5),key_mode==='adaptive'?'delta':'interval');
  assert.equal(decide(1,80),key_mode==='fixed'?'delta':'scene');
}
console.log('PASS pixel reconstruction and key policies');
// Policy replay, not a throughput benchmark. A cut off the fixed schedule.
for(const key_mode of ['fixed','adaptive','hybrid']){
  let depth=0;const resets=[];
  for(let i=0;i<100;i++){
    const why=frameMode(i!==0,{depth},{key_interval:30,key_mode,scene_threshold:0.6},i===44?92:6,100);
    if(why==='delta')depth++;
    else{resets.push(i);depth=0;}
  }
  console.log('100-output simulation',key_mode,resets);
}
