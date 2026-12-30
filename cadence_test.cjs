const assert=require('node:assert/strict');
require('./extension/cadence.js');
const {Cadence}=globalThis.VisualCadence;
const rgb=(v=0)=>Uint8Array.from({length:96*54*4},(_,i)=>i%4===3?255:v);
const c=new Cadence({fps:8,min_fps:1,adaptive:true,stable_ms:300,change_threshold:.002});
assert.equal(c.observe(rgb(),0,'view',1).stable,false);
assert.equal(c.observe(rgb(),150,'view',2).stable,false);
assert.equal(c.observe(rgb(),350,'view',3).target_fps,1);
assert.equal(c.status().samples,3);
c.observe(rgb(255),360,'view',3); // Duplicate pull must not count as new evidence.
assert.equal(c.status().samples,3);
assert.equal(c.observe(rgb(255),1250,'view',4).target_fps,8);
assert.equal(c.observe(rgb(255),1410,'view',5).stable,false);
assert.equal(c.observe(rgb(255),1620,'view',6).stable,true);
assert.equal(c.observe(rgb(255),1720,'new-viewport',7).stable,false);
assert.equal(c.observe(rgb(255),8000,'new-viewport',8).stable,false); // sampling gap
const drift=new Cadence({fps:8,min_fps:1,adaptive:true,stable_ms:200});
for(let i=0;i<4;i++)drift.observe(rgb(i*7),i*150,'view',i);
assert.equal(drift.status().stable,false); // cumulative change beyond 12 levels
const fixed=new Cadence({fps:5,min_fps:2,adaptive:false,stable_ms:100});
fixed.observe(rgb(),10,'view',1);fixed.observe(rgb(),80,'view',2);
assert.equal(fixed.observe(rgb(),180,'view',3).target_fps,5);
console.log('PASS adaptive rate, quiet hysteresis, duplicate/gap/reset, cumulative drift and fixed mode');
