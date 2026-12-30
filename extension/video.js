// Chrome offscreen document. No audio, no recording, one canvas retained.
let state;
function closeVideo(s){
  if(!s)return;
  if(s===state)state=null;
  clearTimeout(s.expiry);clearTimeout(s.scheduled);s.raw=null;
  clearTimeout(s.startTimer);
  if(s.frameCallback!=null)s.video?.cancelVideoFrameCallback?.(s.frameCallback);
  s.video?.pause();
  if(s.video)s.video.srcObject=null;
  s.media?.getTracks().forEach(t=>t.stop());
  s.frame=null;
  s.reject?.(Error('Video stopped'));
}
function end(s){
  if(state!==s)return;
  closeVideo(s);
  chrome.runtime.sendMessage({type:'ended',id:s.id}).catch(()=>{});
}
async function handleVideo(m){
  if(m.op==='stop'){if(state?.id===m.id)closeVideo(state);return {};}
  if(m.op==='start'){
    closeVideo(state);
    const s=state={id:m.id,sequence:0,cadence:new VisualCadence.Cadence(m)};
    s.expiry=setTimeout(()=>end(s),Math.max(0,m.until-Date.now()));
    try{
      const mandatory={chromeMediaSource:'tab',chromeMediaSourceId:m.streamId,maxFrameRate:m.fps};
      // Default Chrome track may be sized to the physical screen rather than the tab
      // and contain letterboxing. Request proportional upper bounds, without min
      // constraints which might resize the actual web contents to a fixed aspect.
      if(Number.isInteger(m.maxWidth)&&Number.isInteger(m.maxHeight)&&m.maxWidth>=2&&m.maxHeight>=2&&m.maxWidth*m.maxHeight<=8500000){
        mandatory.maxWidth=m.maxWidth;mandatory.maxHeight=m.maxHeight;
      }
      s.media=await navigator.mediaDevices.getUserMedia({audio:false,video:{mandatory}});
      if(state!==s)throw Error('Capture interrupted');
      const track=s.media.getVideoTracks()[0];
      track.onended=()=>end(s);
      const video=s.video=document.createElement('video');
      video.muted=true;video.srcObject=s.media;
      await video.play();
      if(typeof video.requestVideoFrameCallback==='function'){
        const presented=(now,metadata)=>{
          if(state!==s)return;
          // Callback delivery can be delayed; use the actual presentation time
          // rather than when JS happened to execute, or fail closed for guards.
          s.presentedAt=Number.isFinite(metadata?.presentationTime)?performance.timeOrigin+metadata.presentationTime:undefined;
          s.frameCallback=video.requestVideoFrameCallback(presented);
        };
        s.frameCallback=video.requestVideoFrameCallback(presented);
      }
      await new Promise((resolve,reject)=>{
        s.reject=reject;
        s.startTimer=setTimeout(()=>reject(Error('No video frames')),4000);
        function draw(){
          if(state!==s)return;
          try{
            if(Date.now()>=m.until){end(s);return;}
            if(video.readyState<2||!video.videoWidth||!video.videoHeight){
              s.scheduled=setTimeout(draw,25);return;
            }
            const start=performance.now(),capture_started_at=Date.now(),source_presented_at=s.presentedAt,w=video.videoWidth,h=video.videoHeight;
            if(w*h>8500000)throw Error('Unsupported video size');
            const bytes=VisualCadence.sample(video,0,0,w,h);
            if(!s.frame||w!==s.frame.width||h!==s.frame.height)s.frame=new OffscreenCanvas(w,h);
            s.frame.getContext('2d',{alpha:false}).drawImage(video,0,0);
            if(s.sequence&&s.lastPulled!==s.sequence)s.cadence.overwritten++;
            s.time=Date.now();s.capture_started_at=capture_started_at;s.source_presented_at=source_presented_at;s.sequence++;s.raw=null;
            s.cadence.observe(bytes,s.time,w+'x'+h,s.sequence);
            clearTimeout(s.startTimer);s.reject=null;resolve();
            // Timed sampling of the latest decoded video image also observes an idle tab.
            s.scheduled=setTimeout(draw,Math.max(15,1000/s.cadence.fps-(performance.now()-start)));
          }catch(e){reject(e);end(s);}
        }
        draw();
      });
    }catch(e){closeVideo(s);throw e;}
  }
  const s=state;
  if(!s||s.id!==m.id||!s.frame)throw Error('Video unavailable');
  const settings=s.media.getVideoTracks()[0]?.getSettings()||{};
  const out={sequence:s.sequence,time:s.time,capture_started_at:s.capture_started_at,source_presented_at:s.source_presented_at,width:s.frame.width,height:s.frame.height,
    track_width:settings.width,track_height:settings.height,...s.cadence.status()};
  if(m.op==='pull'){
    s.lastPulled=out.sequence;
    let raw=s.raw;
    if(!raw){
      const blob=await s.frame.convertToBlob({type:'image/png'});
      const b=new Uint8Array(await blob.arrayBuffer());
      raw='';
      for(let i=0;i<b.length;i+=24576)raw+=btoa(String.fromCharCode(...b.subarray(i,i+24576)));
      if(s!==state)throw Error('Video ended');
      if(s.sequence===out.sequence)s.raw=raw;
    }
    out.raw=raw;
  }
  return out;
}
chrome.runtime.onMessage.addListener((m,sender,reply)=>{
  if(m.target!=='video'||sender.id!==chrome.runtime.id||sender.tab)return;
  handleVideo(m).then(reply,e=>reply({error:e.message}));
  return true;
});
