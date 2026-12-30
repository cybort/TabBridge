import asyncio, json, os, shutil, sys, tempfile, zipfile
from pathlib import Path
from playwright.async_api import async_playwright
from websockets.asyncio.client import connect
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parent
UUID='1abcde00-0123-4567-8888-012345678901'
ID='tabbridge@local.invalid'
async def test(temp):
    ext = temp/'extension'
    shutil.copytree(ROOT/'extension',ext)
    manifest=ROOT/'variants/firefox/manifest.json'
    data=json.loads((manifest if manifest.exists() else ext/'manifest.json').read_text())
    # Only the test copy substitutes host access for a toolbar activeTab gesture.
    data['host_permissions']=['<all_urls>']
    (ext/'manifest.json').write_text(json.dumps(data))
    env = dict(os.environ, HOME=str(temp),USERPROFILE=str(temp))
    cmd = [sys.executable,str(ROOT/'server.py')]
    setup = await asyncio.create_subprocess_exec(*cmd,'--setup',env=env,stdout=asyncio.subprocess.DEVNULL)
    assert await setup.wait()==0
    token=(temp/'.tabbridge/key').read_text()
    config=StdioServerParameters(command=cmd[0],args=cmd[1:],env=env)
    async with stdio_client(config) as streams, ClientSession(*streams) as client, async_playwright() as pw:
        await client.initialize()
        assert len((await client.list_tools()).tools)==14
        async def call(op,fail=False,**args):
            r=await client.call_tool('browser_'+op,args)
            assert r.isError==fail, str(r.content[0])[:300]
            if not fail: return r.content[0].data if op=='screenshot' else json.loads(r.content[0].text)
        ctx=await pw.firefox.launch_persistent_context(str(temp/'profile'),headless=True,args=['--remote-debugging-port=9222'],
            firefox_user_prefs={'extensions.webextensions.uuids':json.dumps({ID:UUID}),'extensions.autoDisableScopes':0})
        with (ext/'worker.js').open('a') as f:
            f.write("""
api.tabs.onUpdated.addListener(async (tabId,change,tab)=>{
  if(change.status!=='complete'||tab.url!=='http://127.0.0.1/fixture')return;
  await api.tabs.create({url:api.runtime.getURL('popup.html'),active:false});
});
""")
        with (ext/'popup.js').open('a') as f:
            f.write("""
(async()=>{
  const [tab]=await api.tabs.query({active:true,currentWindow:true});
  for(let i=0;i<40 && $('extra').options.length<2;i++) await new Promise(r=>setTimeout(r,50));
  $('key').value='TOKEN';
  $('write').click();$('native').click();$('shot').click();$('video').click();
  $('extra').value='http://localhost';
  await update('start');
  await api.scripting.executeScript({target:{tabId:tab.id},func:msg=>document.title='test:'+msg,args:[$('status').textContent]});
})();
""".replace('TOKEN',token))
        with (ext/'manage.js').open('a') as f:
            f.write("""
(async()=>{
  await request('list');
  if(active!=='http://127.0.0.1/fixture')return;
  await request('add',{url:'https://example.org/page?test=1',enabled:false});
  await request('list');
  if(rules.length!==2 || rules[1].url!=='https://example.org/page')return;
  $('query').value='127.0.0.1';
  render();
  $('all').click();
  $('deny').click();
})();
""")
        with (ext/'worker.js').open('a') as f:
            f.write("""
const originalRoute=route;
route=async (s,m)=>{
  const result=await originalRoute(s,m);
  if(m.op==='key' && m.args.key==='Tab')
    setTimeout(()=>api.tabs.create({url:api.runtime.getURL('manage.html'),active:false}),1200);
  return result;
};
""")
        async with connect('ws://127.0.0.1:9222/session',proxy=None) as ws:
            for i,(method,params) in enumerate([('session.new',{'capabilities':{}}),('webExtension.install',{'extensionData':{'type':'path','path':str(ext)}}),('session.end',{})]):
                await ws.send(json.dumps(dict(id=i,method=method,params=params)))
                reply=json.loads(await asyncio.wait_for(ws.recv(),5))
                assert 'error' not in reply,reply
        print("loaded");page=ctx.pages[0]
        await asyncio.sleep(.6)
        await page.route('http://**/*',lambda r:r.fulfill(content_type='text/html',body="""
        <input id="field"><button>OK</button><div id="host"></div>
        <iframe src="http://127.0.0.1/frame"></iframe><iframe src="http://localhost/foreign"></iframe>
        <script>
        const s=host.attachShadow({mode:'open'});s.innerHTML='<button>Open</button><span></span>';
        s.querySelector('span').attachShadow({mode:'closed'}).innerHTML='<button onclick="document.title=123">Closed</button>';
        window.events=[]; for(let ev of ['keydown','mousedown'])addEventListener(ev,e=>{events.push([ev,e.isTrusted]);document.title=JSON.stringify(events)})
        field.oninput=()=>{
          document.title+=':'+field.value;
          if(field.value==='ab')setTimeout(()=>field.classList.add('accepted'),275);
        }
        </script>""" if r.request.url.endswith('fixture') else '<input><button>Iframe</button>'))
        print("goto");await page.goto('http://127.0.0.1/fixture')
        await page.bring_to_front()
        for _ in range(40):
            if (await page.title()).startswith("test:"): break
            await asyncio.sleep(.2)
        print(await page.title())
        snap=await call('snapshot')
        assert any(x["shadow"]=="open" for x in snap["controls"])
        assert snap['shadowRoots']==2
        await call('click',ref=next(x['ref'] for x in snap['controls'] if x['label']=='Closed'))
        assert await page.title()=='123'
        frames=await call('frames')
        assert all(x['allowed'] for x in frames)
        assert len(frames)==3
        for f in frames:
            if f['frame']:
                part=await call('snapshot',frame=f['frame'])
                await call('fill',ref=part['controls'][0]['ref'],text='inside')
        assert all([await f.locator('input').input_value()=='inside' for f in page.frames[1:]])
        await page.bring_to_front()
        import time
        from base64 import b64decode
        async def see(expected,**args):
            t=time.perf_counter()
            res=await client.call_tool('browser_visual',args)
            elapsed=round((time.perf_counter()-t)*1000)
            assert not res.isError,str(res.content[0])[:250]
            meta=json.loads(res.content[0].text)
            assert meta['kind']==expected,meta
            size=0
            if expected=='unchanged':
                assert len(res.content)==1
            else:
                data=res.content[1].data
                assert b64decode(data).startswith(b'\xff\xd8')
                size=len(data)
            print('VISUAL',expected,meta.get('rect'),meta['capture_b64'],size,len(res.content[0].text),elapsed)
            return meta['frame']
        await page.evaluate("""()=>{
          const c=document.createElement('canvas');
          c.width=1000;c.height=380;c.style.display='block';
          document.body.appendChild(c);
          const pen=window.pen=c.getContext('2d');
          pen.fillStyle='#24354a';pen.fillRect(0,0,1000,380);
          pen.font='14px monospace';pen.fillStyle='#ddffee';
          for(let y=20;y<380;y+=20)pen.fillText('TabBridge | Canvas viewport | 1234567890 '.repeat(3),10,y);
        }""")
        await asyncio.sleep(.25)
        import statistics
        a=await see('full')
        measurements={'screenshot':[],'unchanged':[]}
        for _ in range(6):
            for op,args in [('screenshot',{}),('unchanged',{'base':a})]:
                await asyncio.sleep(.15)
                start=time.perf_counter()
                r=await client.call_tool('browser_'+('visual' if args else 'screenshot'),args)
                measurements[op].append(round(1000*(time.perf_counter()-start),1))
                assert not r.isError
                if args: assert json.loads(r.content[0].text)['kind']=='unchanged'
        print('STATIC ms',measurements,{k:statistics.median(v) for k,v in measurements.items()})
        assert await see('unchanged',base=a)==a
        await page.evaluate("()=>{pen.fillStyle='red';pen.fillRect(80,40,40,20)}")
        await asyncio.sleep(.2)
        b=await see('patch',base=a)
        assert await see('unchanged',base=b,wait_ms=240)==b
        await page.evaluate("()=>{pen.fillStyle='green';pen.fillRect(20,35,18,16);pen.fillRect(950,320,20,20)}")
        await asyncio.sleep(.25)
        multi=await client.call_tool('browser_visual',{'base':b})
        meta=json.loads(multi.content[0].text)
        print('MULTI',meta,[len(p.data) for p in multi.content[1:]])
        assert meta['kind']=='patches' and len(meta['patches'])==2 and len(multi.content)==3
        assert meta['patches'][0]['rect'][0]<meta['patches'][1]['rect'][0]
        await see('unchanged',base=meta['frame'])
        c=await see('full',base=a)
        d=await see('full',base=c,region=[0,0,320,240],max_width=160)
        assert await see('unchanged',base=d,region=[0,0,320,240],max_width=160)==d
        assert (await client.call_tool('browser_visual',{'region':[1200,700,400,300]})).isError
        e=await see('full')
        from compose import FrameCanvas
        receiver=FrameCanvas()
        async def observe(**opts):
            before=time.perf_counter()
            result=await client.call_tool('browser_visual',dict(motion=True,canvas_protocol=1,**opts))
            assert not result.isError,result.content[0].text
            info=json.loads(result.content[0].text)
            receiver.apply(result.content)
            assert info['visual_protocol']==1 and receiver.view_id==info['view_id']
            print('OBS',info['kind'],info.get('reason'),info.get('reused_pixels'),info['capture_b64'],sum(len(c.data) for c in result.content[1:]),round(1000*(time.perf_counter()-before)),info.get('sequence'))
            return info
        await page.evaluate("""()=>{
          let x=1321; const image=pen.createImageData(1000,380);
          for(let i=0;i<image.data.length;i+=4){
            x=(Math.imul(x,1664525)+1013904223)>>>0;
            image.data.set([x>>>24,(x>>>16)&255,(x>>>8)&255,255],i);
          }
          pen.putImageData(image,0,0);
        }""")
        await asyncio.sleep(.2)
        m=await observe()
        await page.evaluate('()=>pen.drawImage(pen.canvas,13,19)')
        await asyncio.sleep(.2)
        moved=await observe(base=m['frame'])
        assert moved['kind']=='motion' and moved['reused_pixels']>220000 and moved['view_id']==m['view_id']
        restored=receiver.image.tobytes()
        full=await observe()
        assert restored==receiver.image.tobytes()
        await page.evaluate("()=>{pen.fillStyle='red';pen.fillRect(10,10,40,30)}")
        await asyncio.sleep(.2)
        p=await observe(base=full['frame'],key_mode='fixed',key_interval=2)
        assert p['kind']=='patch'
        await page.evaluate("()=>pen.fillRect(260,75,50,25)")
        await asyncio.sleep(.2)
        fixed=await observe(base=p['frame'],key_mode='fixed',key_interval=2)
        assert fixed['reason']=='interval'
        st=await call('stream',action='start',fps=5,ttl_s=45)
        print('STREAM',st)
        assert st['running'] and st['backend']=='sample'
        latest=await observe(source='latest')
        await asyncio.sleep(.65)
        assert (await call('stream',action='status'))['sequence']>latest['sequence']
        newer=await observe(source='next',base=latest['frame'])
        assert newer['kind']=='unchanged' and newer['sequence']>latest['sequence']
        await page.evaluate("()=>{pen.fillStyle='navy';pen.fillRect(0,0,1000,380);document.body.style.background='black'}")
        await asyncio.sleep(.25)
        cut=await observe(source='next',base=newer['frame'],key_mode='adaptive')
        assert cut['reason']=='scene'
        assert not (await call('stream',action='stop'))['running']
        # Adaptive sampling: static frames downshift, substantial movement restores high cadence.
        st=await call('stream',action='start',backend='sample',fps=6,adaptive=True,min_fps=1,stable_ms=400,ttl_s=30)
        for _ in range(20):
            await asyncio.sleep(.15)
            st=await call('stream',action='status')
            if st['target_fps']==1:break
        assert st['stable'] and st['target_fps']==1,st
        quiet=await observe(source='latest',wait_stable_ms=3500,stable_ms=400)
        assert quiet['stable'] and not quiet['stable_wait_timed_out'],quiet
        await page.evaluate("()=>{pen.fillStyle='yellow';pen.fillRect(0,0,1000,380);document.body.style.background='white'}")
        for _ in range(16):
            await asyncio.sleep(.15)
            st=await call('stream',action='status')
            if st['target_fps']==6:break
        assert not st['stable'] and st['target_fps']==6,st
        print('ADAPTIVE',st)
        assert not (await call('stream',action='stop'))['running']
        await call('visual',True,source='latest')
        # Stable wait soft timeout during deliberate animation.
        await page.evaluate("()=>{let i=0;window.animateFixture=setInterval(()=>{pen.fillStyle=i++%2?'white':'black';pen.fillRect(0,0,1000,380)},85)}")
        timed=await observe(wait_stable_ms=300,stable_ms=2000)
        assert timed['stable_wait_timed_out'] and not timed['stable'],timed
        await page.evaluate("()=>clearInterval(window.animateFixture)")
        # Real local OCR of a Canvas label; non-DOM text and geometry must be tied to the exact raster.
        region=await page.evaluate('''()=>{pen.fillStyle='white';pen.fillRect(0,0,1000,380);
          pen.strokeStyle='black';pen.lineWidth=3;pen.strokeRect(10,10,290,85);
          pen.fillStyle='black';pen.font='32px sans-serif';pen.fillText('OPEN PANEL',25,65);
          const r=pen.canvas.getBoundingClientRect();return [Math.round(r.x),Math.round(r.y),320,115]}''')
        await asyncio.sleep(.2)
        o=await observe(region=region,max_width=320,wait_stable_ms=1600,stable_ms=300)
        assert o['stable'] and o['kind']=='full'
        report=await call('ocr',frame=o['frame'],view_id=o['view_id'],psm=6)
        assert report['pixel_sha256']==o['pixel_sha256']
        assert 'OPEN' in ' '.join(word['text'] for word in report['words']).upper(),report
        assert report['controls'] and all(x['actionability']=='unverified' for x in report['controls'])
        assert all(region[0]<=x['css'][0] and region[1]<=x['css'][1] for x in report['words'])
        print('OCR',len(report['words']),'words',len(report['controls']),'candidate regions',report['ocr_ms'],'ms')
        await call('mouse',True,action='click',x=2,y=2,visual_frame=o['frame'],view_id=o['view_id'])
        await call('mouse',action='move',x=region[0]+40,y=region[1]+40,visual_frame=o['frame'],view_id=o['view_id'])
        await call('ocr',True,frame=o['frame'],view_id=o['view_id'])
        o=await observe(region=region,max_width=320)
        await page.evaluate("()=>{pen.fillStyle='lime';pen.fillRect(0,0,60,60)}")
        await asyncio.sleep(.2)
        await call('ocr',True,frame=o['frame'],view_id=o['view_id'])
        await call('mouse',True,action='click',x=region[0]+40,y=region[1]+40,visual_frame=o['frame'],view_id=o['view_id'])
        # Changed region and stream loss must reset negotiated view identity.
        reset=await observe(region=region,max_width=160,base=o['frame'])
        assert reset['kind']=='full' and reset['view_id']!=o['view_id']
        # A low-rate stream cannot authorize stale OCR or input by verifying its own cached sample.
        def paint_label():
            return page.evaluate("()=>{pen.fillStyle='white';pen.fillRect(0,0,1000,380);pen.fillStyle='black';pen.font='32px sans-serif';pen.fillText('OPEN PANEL',25,65)}")
        await paint_label();await asyncio.sleep(.15)
        await call('stream',action='start',backend='sample',fps=1,ttl_s=35)
        live=await observe(source='latest',region=region,max_width=320)
        report=await call('ocr',frame=live['frame'],view_id=live['view_id'],psm=6)
        assert 'OPEN' in ' '.join(w['text'] for w in report['words']).upper(),report
        fresh=await call('stream',action='status')
        assert fresh['sequence']>=live['sequence']+2,(live,fresh)
        # Capture a new known frame, then alter the canvas while that sample is
        # still the stream's most recent cached frame. Guard must wait for a new
        # actual capture and fail before Firefox native input can dispatch.
        live=await observe(source='next',region=region,max_width=320)
        await page.evaluate("()=>{pen.fillStyle='red';pen.fillRect(0,0,320,115)}")
        await asyncio.sleep(.06)
        cached=await call('stream',action='status')
        assert cached['sequence']==live['sequence'],(cached,live)
        before=await page.evaluate("events.filter(e=>e[0]==='mousedown').length")
        await call('mouse',True,action='click',x=region[0]+40,y=region[1]+40,visual_frame=live['frame'],view_id=live['view_id'])
        assert await page.evaluate("events.filter(e=>e[0]==='mousedown').length")==before
        assert (await call('stream',action='status'))['sequence']>cached['sequence']
        await paint_label();await asyncio.sleep(.15)
        live=await observe(source='next',region=region,max_width=320)
        await page.evaluate("()=>{pen.fillStyle='blue';pen.fillRect(0,0,320,115)}")
        await asyncio.sleep(.06)
        cached=await call('stream',action='status')
        assert cached['sequence']==live['sequence'],(cached,live)
        await call('ocr',True,frame=live['frame'],view_id=live['view_id'],psm=6)
        assert (await call('stream',action='status'))['sequence']>cached['sequence']
        print('STREAM GUARD: two fresh OCR samples, stale cache OCR+mouse blocked before input')
        assert not (await call('stream',action='stop'))['running']
        await page.evaluate("()=>{pen.fillStyle='blue';pen.fillRect(0,0,1000,380);pen.fillRect(0,0,1,1);document.body.style.background='#114488';}")
        await asyncio.sleep(.25)
        await see('full',base=e)
        await call('mouse',action='click',x=18,y=18)
        await call('key',key='a')
        title=(await call('snapshot'))['title']
        print(title)
        assert '["mousedown",true]' in title and '["keydown",true]' in title and title.endswith(':a')
        assert (await call('screenshot')).startswith('/9j/')
        pixel={'kind':'pixel','x':1180,'y':605,'rgb':[17,68,136],'radius':4,'fraction':0.9}
        ready={'kind':'page','ready':'complete','viewport':[1280,720],'url':'http://127.0.0.1/fixture'}
        focused={'kind':'dom','selector':'#field','state':'focused'}
        click={'action':'click','x':18,'y':18,'when':[ready,{'kind':'dom','selector':'#field','state':'hit'},pixel],'after':[focused]}
        key={'action':'key','key':'b','when':[focused,{'kind':'dom','selector':'input','state':'enabled','frame':next(f['frame'] for f in frames if f['frame'])}]}
        key['after']=[{'kind':'dom','state':'exists','selector':'#field.accepted'}]
        key['after_ms']=1500
        bad={**key,'key':'x','when':[{**pixel,'rgb':[255,0,0]}],'wait_ms':130}
        result=await call('batch',steps=[click,key,bad,key])
        print("BATCH pixel",result)
        assert result['dispatched']==[0,1] and result['stopped_at']==2 and result['reason']=='pixel' and not result['uncertain']
        assert (await call('snapshot'))['title'].endswith(':ab')
        result=await call('batch',steps=[{**key,'after':[{'kind':'dom','selector':'#missing','state':'visible'}],'after_ms':150},key])
        print('BATCH after',result)
        assert result['phase']=='after' and result['dispatched']==[0] and not result['ok']
        result=await call('batch',steps=[key,key])
        assert result['ok'] and result['dispatched']==[0,1],result
        assert (await call('snapshot'))['title'].endswith(':abbbb')
        await call('mouse',action='move',x=42,y=45)
        await call('mouse',action='double',x=14,y=18)
        await call('mouse',action='drag',x=14,y=18,end_x=23,end_y=19)
        await call('mouse',action='wheel',x=30,y=30,dy=40)
        await call('key',key='Tab',shift=True)
        await asyncio.sleep(5)
        await call('snapshot',True)
        await ctx.close()
        print("PASS Firefox")
with tempfile.TemporaryDirectory() as tmp:
    asyncio.run(test(Path(tmp)))
