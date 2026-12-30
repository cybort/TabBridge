"""Real Chrome tabCapture fixture under X11/Xvfb.
Uses a temporary extension action shortcut to obtain the real activeTab grant.
Only the fixture copy auto-fills permission controls; shipped code is unchanged.
"""
import asyncio
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

from compose import FrameCanvas
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from playwright.async_api import async_playwright

ROOT=Path(__file__).resolve().parent

async def test(temp):
    if not shutil.which("xdotool") or not os.environ.get("DISPLAY"):
        raise RuntimeError("Run this test under X11/Xvfb with xdotool")
    ext=temp/"extension";shutil.copytree(ROOT/"extension",ext)
    env=dict(os.environ,HOME=str(temp),USERPROFILE=str(temp))
    cmd=[sys.executable,str(ROOT/"server.py")]
    p=await asyncio.create_subprocess_exec(*cmd,"--setup",env=env,stdout=asyncio.subprocess.DEVNULL)
    assert await p.wait()==0
    key=(temp/".tabbridge/key").read_text().strip()
    manifest=ext/"manifest.json"
    data=json.loads(manifest.read_text())
    assert "host_permissions" not in data # No pre-granted all-site access in this native capture test.
    data["commands"]={"_execute_action":{"suggested_key":{"default":"Alt+Shift+Y"}}}
    manifest.write_text(json.dumps(data))
    with (ext/"popup.js").open("a",encoding="utf-8") as f:
        f.write("""
(async()=>{
  for(let i=0;i<60&&$('form').hidden;i++)await new Promise(r=>setTimeout(r,50));
  if($('form').hidden)return;
  $('key').value=TOKEN;
  $('shot').click();$('video').click();
  await update('start');
  if(!$('stop').hidden)window.close();
})();
""".replace("TOKEN",json.dumps(key)))
    config=StdioServerParameters(command=cmd[0],args=cmd[1:],env=env)
    async with stdio_client(config) as streams,ClientSession(*streams) as client,async_playwright() as pw:
        await client.initialize()
        ctx=await pw.chromium.launch_persistent_context(str(temp/"profile"),headless=False,channel="chromium",
            executable_path=os.getenv("CHROME"),ignore_default_args=["--disable-extensions"],
            args=[f"--disable-extensions-except={ext}",f"--load-extension={ext}","--window-size=1280,900"],no_viewport=True)
        try:
            worker=next(iter(ctx.service_workers),None) or await ctx.wait_for_event("serviceworker",timeout=15000)
            page=ctx.pages[0]
            await page.route("http://127.0.0.1/**",lambda r:r.fulfill(content_type="text/html",body="""<!DOCTYPE html>
<title>TabBridge Native Fixture</title><body style="margin:0"><canvas style="display:block"></canvas>
<script>let canvas=document.querySelector('canvas'),pen=canvas.getContext('2d');canvas.width=innerWidth;canvas.height=innerHeight;
let i=0,interval;
function render(color){
 const w=canvas.width,h=canvas.height,rw=Math.round(w*.12),rh=Math.round(h*.12);
 pen.fillStyle=color;pen.fillRect(0,0,w,h);
 for(const [x,y,c] of [[0,0,'#fff'],[w-rw,0,'#ff0'],[0,h-rh,'#0f0'],[w-rw,h-rh,'#0ff']]){
   pen.fillStyle=c;pen.fillRect(x,y,rw,rh);
 }
}
window.quiet=()=>{clearInterval(interval);render('#00a000')};
window.animate=()=>{clearInterval(interval);interval=setInterval(()=>render(i++%2?'#f00':'#00f'),90)};
animate();
</script>"""))
            await page.goto("http://127.0.0.1/fixture")
            await page.bring_to_front()
            async def xdotool(*args,timeout=4):
                proc=await asyncio.create_subprocess_exec("xdotool",*args,
                    stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
                try:
                    out,err=await asyncio.wait_for(proc.communicate(),timeout)
                    return proc.returncode,out.decode(errors="replace"),err.decode(errors="replace")
                except TimeoutError:
                    proc.kill();await proc.wait()
                    return 1,"","X11 command timed out"
            # Chromium can replace its initial X11 window during browser startup.
            # Retry only discovery/focus, never a dispatched toolbar action.
            focused=False;diagnostic=""
            for _ in range(30):
                await page.bring_to_front()
                code,out,err=await xdotool("search","--onlyvisible","--name","TabBridge Native Fixture")
                diagnostic=err
                if code==0:
                    for window in reversed(out.splitlines()):
                        code,_,err=await xdotool("windowfocus","--sync",window)
                        diagnostic=err
                        if code:continue
                        code,focus,err=await xdotool("getwindowfocus")
                        diagnostic=err
                        if code:continue
                        code,title,err=await xdotool("getwindowname",focus.strip())
                        diagnostic=err
                        if code==0 and "TabBridge Native Fixture" in title:
                            focused=True;break
                if focused:break
                await asyncio.sleep(.15)
            assert focused,"Unable to focus Chrome's live fixture window: "+diagnostic
            # Real keyboard command routed by browser UI, not CDP page key injection.
            code,_,err=await xdotool("key","alt+shift+y")
            assert code==0,err
            async def invoke(name,**args):
                r=await client.call_tool("browser_"+name,args)
                assert not r.isError,r.content[0].text[:600]
                return json.loads(r.content[0].text)
            for _ in range(50):
                await asyncio.sleep(.2)
                r=await client.call_tool("browser_snapshot",{})
                if not r.isError:break
            else: raise AssertionError("Toolbar action did not authorize fixture")
            # Ensure popup has closed before requesting explicit native video capture.
            await page.bring_to_front();await asyncio.sleep(.3)
            st=await invoke("stream",action="start",backend="video",fps=8,adaptive=True,min_fps=1,stable_ms=400,ttl_s=30)
            assert st["running"] and st["backend"]=="tabCapture",st
            res=await client.call_tool("browser_visual",{"source":"next","motion":True,"canvas_protocol":1,"max_width":640})
            assert not res.isError,res.content[0].text
            m=json.loads(res.content[0].text)
            assert m["format"]=="png" and m["visual_protocol"]==1 and len(res.content)==2
            canvas=FrameCanvas();canvas.apply(res.content)
            # A scaled tab track can differ in RGB due to video encoding, but
            # all four uniquely colored viewport corners must map to their expected
            # normalized positions, not a larger screen raster/letterbox.
            w,h=canvas.image.size
            markers=[(.05,.05,(255,255,255)),(.95,.05,(255,255,0)),
                     (.05,.95,(0,255,0)),(.95,.95,(0,255,255))]
            colors=[]
            for x,y,expected in markers:
                observed=canvas.image.getpixel((round((w-1)*x),round((h-1)*y)))
                colors.append(observed)
                assert all(abs(a-b)<=50 for a,b in zip(observed,expected)),(m,observed,expected)
            print('TAB VIDEO GEOMETRY',m['viewport'],m['size'],'corner colors',colors,flush=True)
            await page.evaluate("quiet()")
            for _ in range(24):
                await asyncio.sleep(.2)
                st=await invoke("stream",action="status")
                if st["target_fps"]==1:break
            assert st["stable"] and st["target_fps"]==1,st
            await page.evaluate("animate()")
            for _ in range(18):
                await asyncio.sleep(.2)
                st=await invoke("stream",action="status")
                if st["target_fps"]==8:break
            assert not st["stable"] and st["target_fps"]==8,st
            print("Native Chrome stream adaptive status",st)
            assert not (await invoke("stream",action="stop"))["running"]
            for _ in range(30):
                active=await worker.evaluate("async()=> (await chrome.tabCapture.getCapturedTabs()).filter(x=>x.status==='active').length")
                if not active:break
                await asyncio.sleep(.1)
            assert not active,"tabCapture remained active after stop"
            await invoke("release")
        finally:
            await ctx.close()
    print("PASS real Chrome native tab video, adaptive sample rate, negotiated PNG, stop and release")

if __name__=="__main__":
    with tempfile.TemporaryDirectory(prefix="tabbridge-native-chrome-") as path:
        asyncio.run(test(Path(path)))
