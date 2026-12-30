// Chrome offscreen document. No audio, no recording, one canvas retained.
let state;
function closeVideo(s){
  if(!s)return;
  if(s===state)state=null;
  clearTimeout(s.expiry);clearTimeout(s.scheduled);s.raw=null;
  clearTimeout(s.startTimer);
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
    const s=state={id:m.id,sequence:0};
    s.expiry=setTimeout(()=>end(s),Math.max(0,m.until-Date.now()));
    try{
      s.media=await navigator.mediaDevices.getUserMedia({audio:false,video:{mandatory:{
        chromeMediaSource:'tab',chromeMediaSourceId:m.streamId,maxFrameRate:m.fps}}});
      if(state!==s)throw Error('Capture interrupted');
      const track=s.media.getVideoTracks()[0];
      track.onended=()=>end(s);
      const video=s.video=document.createElement('video');
      video.muted=true;video.srcObject=s.media;
      await video.play();
      await new Promise((resolve,reject)=>{
        s.reject=reject;
        s.startTimer=setTimeout(()=>reject(Error('No video frames')),4000);
        function draw(){
          if(state!==s)return;
          try{
            const delay=s.time?1000/m.fps-(Date.now()-s.time):0;
            if(delay>3){s.scheduled=setTimeout(draw,delay);return;}
            {
              const w=video.videoWidth,h=video.videoHeight;
              if(!w||!h||w*h>8500000)throw Error('Unsupported video size');
              if(!s.frame||w!==s.frame.width||h!==s.frame.height)s.frame=new OffscreenCanvas(w,h);
              s.frame.getContext('2d').drawImage(video,0,0);
              s.time=Date.now();s.sequence++;s.raw=null;
              clearTimeout(s.startTimer);s.reject=null;resolve();
            }
            video.requestVideoFrameCallback(draw);
          }catch(e){reject(e);end(s);}
        }
        video.requestVideoFrameCallback(draw);
      });
    }catch(e){closeVideo(s);throw e;}
  }
  const s=state;
  if(!s||s.id!==m.id||!s.frame)throw Error('Video unavailable');
  const out={sequence:s.sequence,time:s.time};
  if(m.op==='pull'){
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
