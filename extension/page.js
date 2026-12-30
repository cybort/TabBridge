(()=>{
  if(!/^https?:$/.test(location.protocol)) return null;
  if(globalThis.tabBridgeInstalled) return location.origin;
  globalThis.tabBridgeInstalled = true;
  const selector = 'a[href],button,input,textarea,select,summary,[role=button],[role=link],[role=checkbox],[role=tab]';
  const visible = e => e.isConnected && e.getClientRects().length &&
    (e.checkVisibility?.({checkOpacity:true,checkVisibilityCSS:true}) ?? true) && !e.closest('[inert]');
  const sensitive = e => e.matches('input[type=password i],input[type=file i],input[type=hidden i]') ||
    /password|one-time-code|cc-|webauthn/i.test(e.autocomplete||'');
  const clean = t => (t||'').replace(/\s+/g,' ').trim().slice(0,140);
  function scan(){
    const controls=[], shadows=[], stack=[document];
    let roots=0;
    while(stack.length){
      const root=stack.pop();
      for(const e of root.querySelectorAll('*')){
        if(e.matches(selector) && !sensitive(e) && visible(e)) controls.push(e);
        if(!e.localName.includes('-') && !/^(article|aside|blockquote|body|div|footer|h[1-6]|header|main|nav|p|section|span)$/.test(e.localName)) continue;
        const nested=e.shadowRoot || e.openOrClosedShadowRoot || globalThis.chrome?.dom?.openOrClosedShadowRoot?.(e);
        if(nested){
          stack.push(nested);
          roots++;
          if(visible(e)) shadows.push(Array.from(nested.childNodes).filter(n=>n.nodeType===3 || (n.nodeType===1 && visible(n))).map(n=>n.nodeType===3?n.data:n.innerText||'').join(' '));
        }
      }
    }
    return {controls,roots,text:[document.body?.innerText||'',...shadows].join('\n')};
  }
  function describe(e) {
    const item = {
      shadow:e.getRootNode().mode || null,
      rect:['x','y','width','height'].map(k=>Math.round(e.getBoundingClientRect()[k])),
      tag:e.localName, role:e.getAttribute('role'), type:e.type,
      label:clean(e.getAttribute('aria-label') || e.labels?.[0]?.innerText ||
        (e.matches('input,textarea,select')?'':e.innerText) || e.placeholder || e.title || e.name),
      disabled:e.matches(':disabled,[aria-disabled=true]'), checked:e.checked
    };
    if(e.localName==='select'){
      item.options = Array.from(e.options).slice(0,80).map(o=>clean(o.label));
      item.selected = e.selectedIndex;
    }
    return item;
  }
  function fingerprint(e){
    const {rect,...info}=describe(e); return JSON.stringify([info,e.href,e.name,e.form?.action,e.formAction]);
  }
  (globalThis.browser||chrome).runtime.onConnect.addListener(port=>{
    if(port.name!=='tabbridge') return;
    const refs = new Map();
    let mark, timer;
    const clear=()=>{if(mark) document.documentElement.removeAttribute(mark); mark=null; clearTimeout(timer);};
    const close = ()=>{clear();port.disconnect();};
    window.addEventListener('pagehide',close,{once:true});
    port.onDisconnect.addListener(()=>{clear();window.removeEventListener('pagehide',close);});
    function run(op,a){
      if(op==='cleanup'){clear();return true;}
      if(op==='probe' || op==='verify'){
        if(a.native && !document.hasFocus()) throw Error('Focus the shared tab');
        if(a.marker){
          const name='data-tabbridge-'+a.marker;
          if(op==='verify' && (!mark || mark!==name || !document.documentElement.hasAttribute(name))) throw Error('Expired input');
          if(op==='probe'){
            clear(); mark=name;
            document.documentElement.setAttribute(mark,'1');
            timer=setTimeout(clear,10000);
          }
        }
        return {url:location.href,width:innerWidth,height:innerHeight,pixelRatio:globalThis.devicePixelRatio??1,
          visualScale:globalThis.visualViewport?.scale??1,visualOffsetX:globalThis.visualViewport?.offsetLeft??0,
          visualOffsetY:globalThis.visualViewport?.offsetTop??0,visualWidth:globalThis.visualViewport?.width??innerWidth,
          visualHeight:globalThis.visualViewport?.height??innerHeight};
      }
      if(op==='conditions'){
        for(const c of a.list){
          if(c.kind==='page'){
            if((c.url && location.href!==c.url) ||
               (c.title_contains && !document.title.includes(c.title_contains)) ||
               (c.ready && document.readyState!==c.ready) ||
               (c.viewport && (innerWidth!==c.viewport[0]||innerHeight!==c.viewport[1])) ||
               (c.scroll && (Math.round(scrollX)!==c.scroll[0]||Math.round(scrollY)!==c.scroll[1])))
              return {blocked:'page',index:c.index};
            continue;
          }
          if(c.kind!=='dom')throw Error('Unknown condition');
          let nodes;
          try{nodes=document.querySelectorAll(c.selector);}catch{throw Error('Invalid selector at '+c.index);}
          if(c.state==='absent' ? nodes.length===0 : c.state==='exists' && nodes.length)continue;
          const e=nodes[0];
          if(nodes.length!==1 || !e || sensitive(e))return {blocked:'dom:'+c.state,index:c.index};
          let ok=false;
          switch(c.state){
            case 'visible':ok=!!visible(e);break;
            case 'enabled':ok=visible(e)&&!e.matches(':disabled,[aria-disabled=true]');break;
            case 'focused':ok=document.hasFocus()&&document.activeElement===e;break;
            case 'hit':{
              const target=document.elementFromPoint(a.x,a.y);
              ok=visible(e) && !!target && e.contains(target);break;
            }
            case 'checked':ok=e.checked===true||e.getAttribute('aria-checked')==='true';break;
            case 'text':ok=visible(e)&&(e.innerText||'').includes(c.text);break;
          }
          if(!ok)return {blocked:'dom:'+c.state,index:c.index};
        }
        return {ok:true};
      }
      if(op==='snapshot'){
        refs.clear();
        const nonce = Array.from(crypto.getRandomValues(new Uint8Array(8)),x=>x.toString(16).padStart(2,'0')).join('');
        const {text,controls:all,roots}=scan();
        const controls = [];
        let size=0;
        for(let i=a.start;i<all.length && controls.length<80;i++){
          const e=all[i],ref=nonce+'-'+i;
          const item={ref,...describe(e)};
          size+=JSON.stringify(item).length;
          if(size>48000) break;
          refs.set(ref,[e,fingerprint(e)]);
          controls.push(item);
        }
        const next=a.start+controls.length;
        return {shadowRoots:roots,viewport:{width:innerWidth,height:innerHeight,dpr:devicePixelRatio},origin:location.origin,path:location.pathname.slice(0,1024),title:clean(document.title),
          text:text.slice(a.offset,a.offset+6000),nextOffset:text.length>a.offset+6000?a.offset+6000:null,
          controls,nextStart:next<all.length?next:null,scrollY};
      }
      if(op==='scroll'){
        window.scrollBy({top:a.dy,behavior:'instant'});
        return {scrollY};
      }
      const [e,stamp]=refs.get(a.ref)||[];
      if(!e || !visible(e) || sensitive(e) || stamp!==fingerprint(e)) throw Error('Stale ref. Take a fresh snapshot.');
      if(e.matches(':disabled,[aria-disabled=true]')) throw Error('Disabled');
      refs.clear();
      if(op==='click'){
        if(e.closest('a[href]') && !/^https?:$/i.test(e.closest('a[href]').protocol)) throw Error('Unsupported link');
        e.click();
      } else if(op==='fill'){
        if(!(e instanceof HTMLTextAreaElement || (e instanceof HTMLInputElement && ['text','search','email','tel','url'].includes(e.type))) || e.readOnly)
          throw Error('Unsupported input');
        if(e.maxLength>=0 && a.text.length>e.maxLength) throw Error('Text too long');
        e.focus();
        if(!visible(e)||sensitive(e)||stamp!==fingerprint(e)) throw Error('Field changed on focus');
        Object.getOwnPropertyDescriptor(Object.getPrototypeOf(e),'value').set.call(e,a.text);
        e.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'insertText',data:a.text}));
        e.dispatchEvent(new Event('change',{bubbles:true}));
      } else if(op==='select'){
        if(e.localName!=='select'||e.multiple||a.index>=80||!e.options[a.index]||e.options[a.index].matches(':disabled')) throw Error('Unsupported option');
        e.selectedIndex=a.index;
        for(const type of ['input','change']) e.dispatchEvent(new Event(type,{bubbles:true}));
      } else throw Error('Unknown operation');
      return {dispatched:op,refreshSnapshot:true};
    }
    port.onMessage.addListener(({id,op,args})=>{
      try {port.postMessage({id,result:run(op,args)});}
      catch(e){port.postMessage({id,error:e.message});}
    });
  });
  return location.origin;
})()
