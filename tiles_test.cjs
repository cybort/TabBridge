const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const src=fs.readFileSync('extension/worker.js','utf8');
const diff=vm.runInNewContext(src.slice(src.indexOf('function changed('),src.indexOf('async function visual('))+';changed');
let seed=721;
const random=()=>((seed=(Math.imul(1664525,seed)+1013904223)>>>0)/4294967296);
for(let i=0;i<250;i++){
  const w=1+Math.floor(random()*1024),h=1+Math.floor(random()*650),limit=1+i%12;
  const a=new Uint32Array(w*h),b=a.slice(),points=[];
  for(let n=0;n<i%83;n++){
    const p=Math.floor(random()*a.length);b[p]=1;points.push([p%w,Math.floor(p/w)]);
  }
  const rects=diff(a,b,w,h,limit);
  assert(rects.length<=limit);
  if(!points.length)assert(!rects.length);
  for(const [x,y] of points)assert(rects.some(([l,t,u,v])=>l<=x&&t<=y&&l+u>x&&t+v>y));
  for(const r of rects){
    const [x,y,u,v]=r;assert(x>=0&&y>=0&&x+u<=w&&y+v<=h);
    for(const s of rects)if(r!==s)assert(x+u<=s[0]||y+v<=s[1]||s[0]+s[2]<=x||s[1]+s[3]<=y);
  }
}
console.log('PASS 250 randomized rectangle coverage, bounds, count and nonoverlap cases');
