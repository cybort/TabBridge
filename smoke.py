"""Integration test with a temporary profile, local fixture and real stdio MCP."""
import asyncio, json, os, shutil, sys, tempfile
from pathlib import Path
from playwright.async_api import async_playwright, expect
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parent

async def test(temp):
    ext = temp / 'extension'
    shutil.copytree(ROOT/'extension',ext)
    manifest = ext/'manifest.json'
    data = json.loads(manifest.read_text(encoding='utf8'))
    # Headless Chromium doesn't grant activeTab when opening popup.html as a test tab.
    data['host_permissions'] = ['<all_urls>']
    manifest.write_text(json.dumps(data),encoding='utf8')
    env = dict(os.environ, HOME=str(temp),USERPROFILE=str(temp))
    cmd = [sys.executable,str(ROOT/'server.py')]
    setup = await asyncio.create_subprocess_exec(*cmd,'--setup',env=env,stdout=asyncio.subprocess.DEVNULL)
    assert await setup.wait()==0
    token = (temp/'.tabbridge/key').read_text()
    config = StdioServerParameters(command=cmd[0],args=cmd[1:],env=env)
    async with stdio_client(config) as streams, ClientSession(*streams) as client, async_playwright() as pw:
        await client.initialize()
        assert len((await client.list_tools()).tools)==14
        async def call(op, fail=False, **args):
            result=await client.call_tool('browser_'+op,args)
            assert result.isError==fail, result.content[0].text[:300]
            if not fail: return result.content[0].data if op=='screenshot' else json.loads(result.content[0].text)
        await call('snapshot',True)
        ctx=await pw.chromium.launch_persistent_context(str(temp/'browser'),executable_path=os.getenv('CHROME'),
            channel='chromium',ignore_default_args=['--disable-extensions'],headless=True,no_viewport=True,args=[f'--disable-extensions-except={ext}',f'--load-extension={ext}','--window-size=1280,900','--force-device-scale-factor=1'])
        worker=next(iter(ctx.service_workers),None) or await ctx.wait_for_event('serviceworker',timeout=6000)
        page=ctx.pages[0]
        await page.route('http://127.0.0.1/**',lambda r:r.fulfill(content_type='text/html',body="""
        <input placeholder="search"><input type=password value="DO_NOT_SEND">
        <select><option>A</option><option>B</option></select>
        <button onclick="this.textContent='done'">Go</button><div style="height:3000px"></div>"""))
        await page.goto('http://127.0.0.1/fixture')
        popup=await ctx.new_page()
        await popup.goto(worker.url.replace('worker.js','popup.html'))
        await page.bring_to_front()
        await popup.fill('#key',token)
        async def connect(write=False):
            if write:
                for option in ['#write','#native','#shot','#video']: await popup.check(option)
            await popup.click('#start')
            try: await expect(popup.locator('#status')).to_contain_text('127.0.0.1',timeout=10000)
            except Exception:
                print(await popup.inner_text('body'))
                raise
        await connect()
        snap=await call('snapshot')
        assert 'DO_NOT_SEND' not in str(snap) and len(snap['controls'])==3
        await call('click',True,ref=snap['controls'][2]['ref'])
        await popup.click('#stop')
        await popup.wait_for_selector('#start')
        await call('snapshot',True)
        await connect(True)
        async def ref(i): return (await call('snapshot'))['controls'][i]['ref']
        old=await ref(2)
        await call('fill',ref=await ref(0),text='hello')
        assert await page.locator('input').first.input_value()=='hello'
        await call('click',True,ref=old)
        await call('select',ref=await ref(1),index=1)
        assert await page.locator('select').input_value()=='B'
        old=await ref(2)
        await page.locator('button').evaluate("e=>e.textContent='changed'")
        await call('click',True,ref=old)
        await call('click',ref=await ref(2))
        assert await page.inner_text('button')=='done'
        assert (await call('scroll',dy=300))['scrollY']==300
        await call('scroll',dy=-300)
        await page.bring_to_front()
        await page.evaluate('''()=>{
            document.addEventListener('mousedown',e=>window.mouseTrusted=e.isTrusted);
            document.addEventListener('keydown',e=>window.keyTrusted=e.isTrusted);
            document.body.appendChild(document.createElement('div')).attachShadow({mode:'closed'}).innerHTML='<button>Shadow</button>';
            document.body.appendChild(document.createElement('iframe')).src='http://127.0.0.1/frame';
        }''')
        await page.frame_locator('iframe').locator('button').wait_for()
        assert (await call('snapshot'))['shadowRoots']==1
        child=next(f for f in await call('frames') if f['frame'])
        assert len((await call('snapshot',frame=child['frame']))['controls'])==3
        import base64, io
        from PIL import Image, ImageChops
        def compare_jpeg(a,b):
            with Image.open(io.BytesIO(base64.b64decode(a))) as first,Image.open(io.BytesIO(base64.b64decode(b))) as second:
                assert first.size==second.size,(first.size,second.size)
                diff=ImageChops.difference(first.convert('RGB'),second.convert('RGB'))
                return dict(bbox=diff.getbbox(),changed=sum(any(p) for p in diff.getdata()))
        focus=[await f.evaluate("()=>({tag:document.activeElement?.tagName,rect:document.activeElement?.getBoundingClientRect().toJSON()})") for f in page.frames]
        before=await call('screenshot');after=await call('screenshot')
        assert before.startswith('/9j/') and after.startswith('/9j/')
        print('BEFORE STATIC FIXTURE',compare_jpeg(before,after),'focus',focus,flush=True)
        # DOM input tests above leave a focused textbox (blinking caret). The static
        # fixture removes dynamic focus/animation and waits for real compositor paint;
        # production capture is unchanged and the assertion still requires exact pixels.
        for f in page.frames:
            await f.add_style_tag(content='*{caret-color:transparent!important;animation:none!important;transition:none!important}')
            await f.evaluate("()=>document.activeElement?.blur()")
        await page.mouse.move(1000,600)
        await page.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
        await asyncio.sleep(.2)
        one=await call('screenshot');two=await call('screenshot')
        static=compare_jpeg(one,two)
        print('STATIC INDEPENDENT JPEG DIFF',static,flush=True)
        assert static['changed']==0,static
        v=await client.call_tool('browser_visual',{})
        assert not v.isError and len(v.content)==2
        base=json.loads(v.content[0].text)['frame']
        unchanged=await call('visual',base=base)
        assert unchanged['kind']=='unchanged',unchanged
        await page.evaluate("document.body.style.background='navy'")
        await asyncio.sleep(.15)
        updated=await client.call_tool('browser_visual',{'base':base})
        assert not updated.isError and len(updated.content)==2
        st=await call('stream',action='start',backend='sample',fps=1,ttl_s=20)
        assert st['running']
        assert (await call('visual',source='latest',motion=True))['format']=='png'
        await call('stream',action='stop')
        await call('mouse',action='click',x=20,y=16)
        await call('key',key='a')
        assert await page.evaluate('window.mouseTrusted && window.keyTrusted')
        from compose import FrameCanvas
        await page.evaluate('''()=>{const c=document.createElement('canvas');
          c.width=320;c.height=120;c.style='position:fixed;top:200px;left:20px';
          document.body.appendChild(c);
          const p=c.getContext('2d');p.fillStyle='white';p.fillRect(0,0,320,120);
          p.fillStyle='black';p.font='38px sans-serif';p.fillText('OPEN PANEL',20,75);
          window.fixturePen=p;}''')
        await asyncio.sleep(.2)
        receiver=FrameCanvas()
        async def report_geometry():
            metrics=await page.evaluate("()=>({width:innerWidth,height:innerHeight,dpr:devicePixelRatio,visual:{width:visualViewport.width,height:visualViewport.height,offsetX:visualViewport.offsetLeft,offsetY:visualViewport.offsetTop,scale:visualViewport.scale},panel:window.fixturePen?.canvas.getBoundingClientRect().toJSON()})")
            tab=await worker.evaluate("async()=>{const [tab]=await chrome.tabs.query({active:true,lastFocusedWindow:true});return {width:tab.width,height:tab.height}}")
            with Image.open(io.BytesIO(base64.b64decode(await call('screenshot')))) as raw:
                metrics['bitmap']=list(raw.size)
            with Image.open(io.BytesIO(await page.screenshot())) as actual:
                metrics['independent_bitmap']=list(actual.size)
            print('CHROME GEOMETRY',metrics,'tab',tab,flush=True)
            assert abs(metrics['bitmap'][0]-metrics['width']*metrics['dpr'])<=2 and abs(metrics['bitmap'][1]-metrics['height']*metrics['dpr'])<=2,metrics
            return metrics
        metrics=await report_geometry()
        opts={'canvas_protocol':1,'motion':True,'region':[20,200,320,120],'max_width':320}
        res=await client.call_tool('browser_visual',opts)
        assert not res.isError,res.content[0].text
        proof=json.loads(res.content[0].text);receiver.apply(res.content)
        assert proof['kind']=='full' and proof['visual_protocol']==1
        with Image.open(io.BytesIO(await page.screenshot())) as independently:
            assert proof['size']==[320,120] and metrics['dpr']==1,proof
            expected=independently.convert('RGB').crop((20,200,340,320))
            assert ImageChops.difference(expected,receiver.image).getbbox() is None,'ROI mismatch after debugger attach'
        o=await call('ocr',frame=proof['frame'],view_id=proof['view_id'],psm=6)
        assert o['pixel_sha256']==proof['pixel_sha256'] and 'OPEN' in ' '.join(w['text'] for w in o['words']).upper(),o
        await call('mouse',True,action='click',x=2,y=2,visual_frame=proof['frame'],view_id=proof['view_id'])
        await call('mouse',action='move',x=60,y=240,visual_frame=proof['frame'],view_id=proof['view_id'])
        res=await client.call_tool('browser_visual',opts)
        assert not res.isError,res.content[0].text
        proof=json.loads(res.content[0].text);receiver.apply(res.content)
        await page.evaluate("()=>{fixturePen.fillStyle='lime';fixturePen.fillRect(0,0,80,80)}")
        await asyncio.sleep(.2)
        await call('ocr',True,frame=proof['frame'],view_id=proof['view_id'])
        await call('mouse',True,action='click',x=60,y=240,visual_frame=proof['frame'],view_id=proof['view_id'])
        await page.evaluate("fixturePen.canvas.remove()")
        await worker.evaluate("async()=>{const [tab]=await chrome.tabs.query({active:true,lastFocusedWindow:true});await chrome.tabs.setZoom(tab.id,1.25)}")
        await asyncio.sleep(.25)
        zoom=await report_geometry()
        assert abs(zoom['dpr']-1.25)<.02,zoom
        z=await client.call_tool('browser_visual',{'canvas_protocol':1,'motion':True,'base':proof['frame'],'max_width':1280})
        assert not z.isError,z.content[0].text
        zmeta=json.loads(z.content[0].text);receiver.apply(z.content)
        assert zmeta['kind']=='full' and zmeta['view_id']!=proof['view_id']
        batch=await call('batch',steps=[{'action':'move','x':100,'y':400,
             'when':[{'kind':'pixel','x':100,'y':400,'rgb':[0,0,128],'tolerance':25,'radius':2,'fraction':.9}]}])
        assert batch['ok'] and batch['dispatched']==[0],batch
        await worker.evaluate("async()=>{const [tab]=await chrome.tabs.query({active:true,lastFocusedWindow:true});await chrome.tabs.setZoom(tab.id,1)}")
        await asyncio.sleep(.25)
        click={'action':'click','x':20,'y':16,'when':[{'kind':'dom','selector':'input[placeholder]','state':'hit'}]}
        key={'action':'key','key':'b','when':[{'kind':'dom','selector':'input[placeholder]','state':'focused'}]}
        r=await call('batch',steps=[click,key,{**key,'when':[{'kind':'page','title_contains':'missing'}]}])
        assert r['dispatched']==[0,1] and r['stopped_at']==2,r
        await call('release')
        await popup.wait_for_selector('#start')
        await call('snapshot',True)
        await connect()
        await page.reload()
        await popup.wait_for_selector('#start',timeout=3000)
        await call('snapshot',True)
        await ctx.close()
        print("PASS: MCP, pairing, read-only, snapshot, stale refs, fill, select, click, scroll, release, reload")

with tempfile.TemporaryDirectory() as tmp:
    asyncio.run(test(Path(tmp)))
