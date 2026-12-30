// Sampled visual stability and bounded frame cadence. No page text or pixels are logged.
(() => {
  const W = 96, H = 54;
  const sample = (source, x=0, y=0, w=source.width, h=source.height) => {
    const canvas = new OffscreenCanvas(W,H);
    const ctx=canvas.getContext('2d',{alpha:false,willReadFrequently:true});
    ctx.drawImage(source,x,y,w,h,0,0,W,H);
    return ctx.getImageData(0,0,W,H).data;
  };
  class Cadence {
    constructor({fps=8,min_fps=1,adaptive=false,stable_ms=500,change_threshold=.002}={}) {
      this.max=fps;
      this.min=Math.min(min_fps,fps);
      this.fps=fps;
      this.adaptive=adaptive;
      this.stableMs=stable_ms;
      this.threshold=change_threshold;
      this.samples=0;
      this.overwritten=0;
      this.times=[];
      this.lastId=null;
      this.stable=false;
      this.stableFor=0;
      this.ratio=null;
    }
    observe(bytes, now, key, id) {
      if(this.lastId===id&&this.key===key)return this.status();
      const last=this.times.at(-1);
      // Gaps, resize, navigation, or a new source are not evidence of stability.
      const compare=(ref,next)=>{
        let changed=0;
        for(let i=0;i<next.length;i+=4)
          if(Math.max(Math.abs(next[i]-ref[i]),Math.abs(next[i+1]-ref[i+1]),Math.abs(next[i+2]-ref[i+2]))>12)changed++;
        return changed/(next.length/4);
      };
      if(!this.last||this.key!==key||now<last||now-last>Math.max(1600,2200/this.min)){
        this.since=now;this.anchor=bytes.slice();
        this.quietSamples=0;
        this.ratio=null;
      }else{
        this.ratio=Math.max(compare(this.last,bytes),compare(this.anchor,bytes));
        if(this.ratio>this.threshold){
          this.since=now;this.anchor=bytes.slice();
          this.quietSamples=0;
        } else this.quietSamples++;
      }
      this.stableFor=Math.max(0,now-this.since);
      this.stable=this.quietSamples>=2&&this.stableFor>=this.stableMs;
      this.fps=this.adaptive&&this.stable?this.min:this.max;
      this.last=bytes.slice();
      this.key=key;
      this.lastId=id;
      this.samples++;
      this.times.push(now);
      while(this.times.length>31||this.times.length>1&&now-this.times[0]>5000)this.times.shift();
      return this.status();
    }
    status(){
      const spread=this.times.at(-1)-this.times[0];
      return {target_fps:this.fps,stable:this.stable,stable_for_ms:Math.round(this.stableFor),
        changed_ratio:this.ratio,samples:this.samples,overwritten:this.overwritten,
        observed_fps:spread>0?Math.round((this.times.length-1)*10000/spread)/10:null};
    }
  }
  globalThis.VisualCadence={Cadence,sample};
})();
