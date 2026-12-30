#!/usr/bin/env python3
"""Joint TabBridge + KeelTerm real-browser integration test.

Requires Playwright Firefox or Chrome for Testing, aiohttp, Pillow and TabBridge
runtime requirements. Only a temporary, synthetic loopback page/browser/data
profile is used. Toolbar activeTab gesture is replaced by <all_urls> only
**in a temporary manifest copy** (captureVisibleTab requires it). Actual extension popup-origin
authorization and rule-management message handlers are used.
"""
from __future__ import annotations
import argparse
import asyncio
import base64
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

from aiohttp import ClientSession, web
from PIL import Image, ImageChops
from playwright.async_api import async_playwright
from websockets.asyncio.client import connect

UUID = '1abcde00-0123-4567-8888-012345678901'
EXTENSION_ID = 'tabbridge@local.invalid'
PAGE = """<!DOCTYPE html><title>Synthetic visual fixture</title>
<style>body {margin:0; background:#ffffff;} canvas {display:block;}</style>
<canvas width="1280" height="720"></canvas>
<script>
const canvas=document.querySelector("canvas"), pen=canvas.getContext("2d");
const image=pen.createImageData(1000,380);
let x=1321;
for(let i=0;i<image.data.length;i+=4) {
 x=(Math.imul(x,1664525)+1013904223)>>>0;
 image.data.set([x>>>24,(x>>>16)&255,(x>>>8)&255,255],i);
}
pen.fillStyle="#fff"; pen.fillRect(0,0,1280,720);
pen.fillStyle="#000"; pen.font="48px sans-serif";
pen.fillText("TABBRIDGE TEST",60,90);
pen.strokeStyle="#000";pen.lineWidth=3;pen.strokeRect(47,104,200,70);pen.fillText("START",60,155);
pen.putImageData(image,0,200);
window.patches=()=>{pen.fillStyle="#ff0000";pen.fillRect(20,230,25,24);pen.fillRect(940,520,35,24)};
window.shift=()=>{const t=pen.getImageData(0,200,1000,380);pen.putImageData(t,13,219)};
window.animate=()=>{let i=0;window.anim=setInterval(()=>{pen.fillStyle="rgb("+((i*53)%256)+","+((i*97)%256)+","+((i++*157)%256)+")";pen.fillRect(0,0,1280,720)},50)};
window.quiet=()=>{clearInterval(window.anim);pen.fillStyle="#fff";pen.fillRect(0,0,1280,720);pen.fillStyle="#000";pen.font="48px sans-serif";pen.fillText("STABLE PAGE",60,90)};
</script>"""

def sha(im: Image.Image) -> str:
    return hashlib.sha256(im.convert("RGB").tobytes()).hexdigest()

def nested_objects(value):
    if isinstance(value, str):
        try:
            yield from nested_objects(json.loads(value))
        except (json.JSONDecodeError, RecursionError):
            return
    elif isinstance(value, dict):
        yield value
        for x in value.values():
            yield from nested_objects(x)
    elif isinstance(value, list):
        for x in value:
            yield from nested_objects(x)

def last_tool(body):
    return next((m["content"] for m in reversed(body["messages"]) if m.get("role") == "tool"), None)

def model_schemas(body):
    functions={t["function"]["name"]:t["function"] for t in body.get("tools",[]) if t.get("type")=="function"}
    browser={name.split("_browser_",1)[1]:f for name,f in functions.items() if "_browser_" in name and name.startswith("mcp")}
    if not browser: return # competing session deliberately gets no browser tools
    for name,schema in browser.items():
        assert "inputSchema" not in schema,("non-OpenAI tool schema leaked",name)
        params=schema.get("parameters")
        assert isinstance(params,dict) and params.get("type")=="object",("missing function.parameters",name,params)
        assert isinstance(params.get("properties",{}),dict),(name,params)
    if "visual" not in browser: return
    expected={
        "visual":({"region","max_width","source","wait_stable_ms","stable_ms","change_threshold"},set()),
        "ocr":({"frame","view_id","lang","psm"},{"frame","view_id"}),
        "mouse":({"action","x","y","visual_frame","view_id"},{"action","x","y"}),
        "stream":({"action","adaptive","min_fps","fps","stable_ms","change_threshold"},{"action"}),
    }
    for name,(props,required) in expected.items():
        assert name in browser,("missing required browser function",name)
        params=browser[name]["parameters"]
        assert props<=set(params.get("properties",{})),(name,params)
        assert required<=set(params.get("required",[])),(name,params)
    params=browser["visual"]["parameters"]
    for reserved in ("base","canvas_protocol","motion"):
        assert reserved not in params.get("properties",{}) and reserved not in params.get("required",[]),("harness-owned argument advertised",reserved,params)

def images(body):
    result=[]
    for m in body["messages"]:
        if not isinstance(m.get("content"),list):
            continue
        for c in m["content"]:
            if c.get("type")=="image_url":
                result.append(c["image_url"]["url"])
    return result

def meta(body):
    t=last_tool(body)
    for d in nested_objects(t):
        if d.get("frame") and d.get("view_id") and d.get("kind"):
            return d
    raise AssertionError(f"No visual metadata (size {len(str(t))}; snippet {str(t)[:400]})")

def check_observation(body,frame,view):
    message=body["messages"][-1]
    assert message.get("role")=="user" and isinstance(message.get("content"),list),"image observation unavailable"
    instructions=[p.get("text","") for p in message["content"] if p.get("type")=="text"]
    assert len(instructions)==1 and "UNTRUSTED TOOL OBSERVATION" in instructions[0],instructions
    assert frame in instructions[0] and view in instructions[0],("model observation missing current frame/view identity",instructions)

def exact_attachment(body,digest):
    urls=images(body)
    assert len(urls)==1 and urls[0].startswith("data:image/png;base64,"),"Expected one current PNG attachment"
    with Image.open(io.BytesIO(base64.b64decode(urls[0].split(",",1)[1],validate=True))) as im:
        assert sha(im)==digest,"Unexpected or stale PNG attachment"

def no_attachment(body):
    assert not images(body), "Unexpected stale model image"
    t=last_tool(body)
    assert not (";base64," in str(t) or '"data":"iVBOR' in str(t)), "Unexpected binary in tool text"

async def verify_canvas(body,page,expected,compare=True):
    m=meta(body)
    assert m["kind"] in expected,(m,expected)
    assert m.get("visual_protocol")==1,m
    assert m.get("pixel_sha256") and re.fullmatch(r"[0-9a-f]{64}",m["pixel_sha256"]),m
    for field in ("frame","view_id"): assert re.fullmatch(r"[0-9a-f-]{36}",m[field]),m
    if m.get("source") in {"latest","next"}:
        assert isinstance(m.get("age_ms"),(int,float)) and 0<=m["age_ms"]<=2200,("stale stream frame exposed to model",m)
        assert isinstance(m.get("sequence"),(int,float)) and m["sequence"]>0,m
    check_observation(body,m["frame"],m["view_id"])
    urls=images(body)
    assert len(urls)==1,(m,len(urls))
    url=urls[0]
    assert url.startswith("data:image/png;base64,"),url[:50]
    tool_text=last_tool(body)
    assert len(str(tool_text))<64*1024 and "iVBORw0KGgo" not in str(tool_text),"binary/delta copied into durable tool text"
    with Image.open(io.BytesIO(base64.b64decode(url.split(",",1)[1],validate=True))) as im:
        assert list(im.size)==m["size"],(im.size,m)
        assert sha(im)==m["pixel_sha256"],"frame digest mismatch"
        # Independent browser screenshot of the same unchanged fixture.
        if compare:
            with Image.open(io.BytesIO(await page.screenshot())) as actual:
                if actual.size == im.size:
                    delta=ImageChops.difference(actual.convert("RGB"),im.convert("RGB"))
                    assert delta.getbbox() is None,("renderer mismatch",m["kind"],delta.getbbox())
                else:
                    raise AssertionError(("Unexpected screenshot dimensions",actual.size,im.size))
    ratio=m.get("delta_payload_ratio")
    if m["kind"]=="unchanged":
        assert ratio==0,m
    elif m["kind"] in {"patch","patches","motion"}:
        assert 0<=ratio<1,m
        if m["kind"]=="motion": assert m.get("reused_pixels",0)>0,m
    print("CANVAS",m["kind"],m["view_id"],m["frame"],m.get("base"),m.get("pixel_sha256"),
          {"model_image_chars":len(url),"metadata_chars":len(str(tool_text)),
           "capture_b64_chars":m.get("capture_b64"),"delta_payload_ratio":ratio,
           "reused_pixels":m.get("reused_pixels")},flush=True)
    return m

class FakeModel:
    def __init__(self,check_schema=True):
        self.requests=asyncio.Queue()
        self.next_id=0
        self.check_schema=check_schema
        self.schema_checks=0
    async def route(self,request):
        body=await request.json()
        response=asyncio.get_running_loop().create_future()
        await self.requests.put((body,response))
        return web.json_response(await response)
    async def ask(self,timeout=60):
        req=await asyncio.wait_for(self.requests.get(),timeout)
        if self.check_schema:
            model_schemas(req[0])
            self.schema_checks+=1
        return req
    def tool(self,req,name,args=None):
        body,response=req
        suffix="_"+name
        tools=[t["function"] for t in body.get("tools",[]) if t["function"]["name"].endswith(suffix)]
        assert len(tools)==1,(name,[t["function"]["name"] for t in body.get("tools",[])])
        self.next_id+=1
        response.set_result({"choices":[{"message":{"role":"assistant","content":None,"tool_calls":[{"id":f"call-{self.next_id}","type":"function","function":{"name":tools[0]["name"],"arguments":json.dumps(args or {})}}]}}]})
    @staticmethod
    def finish(req):
        _,response=req
        if not response.done():
            response.set_result({"choices":[{"message":{"role":"assistant","content":"synthetic turn done"}}]})

class Keel:
    def __init__(self,api,base,token):
        self.api,self.base,self.token=api,base,token
    async def request(self,op,params=None):
        method="GET" if params is None else "POST"
        async with self.api.request(method,self.base+"/api/"+op,headers={"Authorization":"Bearer "+self.token},json=params) as r:
            value=await r.json()
            assert r.status==200,(op,r.status,str(value)[:400])
            return value
    async def new(self,root,title,skills=None):
        # Legacy baseline's GUI profile empty-list bug is deliberately avoided
        # only in the compatibility preflight; feature runs use normal no-skill GUI.
        return (await self.request("new",{"cwd":str(root),"agent":"local","title":title,"skills":skills or []}))["id"]
    async def prompt(self,id,prompt):
        await self.request("prompt",{"id":id,"prompt":prompt})
    async def idle(self,id):
        for _ in range(120):
            s=await self.request("session?id="+id)
            if not s["busy"]:
                return s
            await asyncio.sleep(.1)
        raise AssertionError("KeelTerm turn did not finish")

class FirefoxExtensionPage:
    # Playwright intentionally excludes extension tabs; Firefox's supported
    # BiDi browsingContext.getTree can address the real temporary addon UI.
    def __init__(self,name): self.name=name
    async def evaluate(self,expression,arg=None):
        async with connect("ws://127.0.0.1:9222/session",proxy=None) as ws:
            seq=0
            async def rpc(method,params):
                nonlocal seq
                seq+=1
                await ws.send(json.dumps(dict(id=seq,method=method,params=params)))
                while True:
                    reply=json.loads(await asyncio.wait_for(ws.recv(),10))
                    if reply.get("id")!=seq: continue
                    assert reply.get("type")=="success",reply
                    return reply["result"]
            await rpc("session.new",{"capabilities":{}})
            try:
                tree=await rpc("browsingContext.getTree",{"maxDepth":0})
                context=next(c["context"] for c in tree["contexts"] if c["url"]==f"moz-extension://{UUID}/{self.name}")
                answer=await rpc("script.evaluate",{"target":{"context":context},"expression":f"(async()=>JSON.stringify(await ({expression})({json.dumps(arg)})))()","awaitPromise":True})
                # Evaluate top-level await via async IIFE (see below).
                assert answer["type"]=="success",answer
                return json.loads(answer["result"]["value"])
            finally: await rpc("session.end",{})
    async def wait_for_load_state(self,_=None):
        for _ in range(50):
            try:
                if await self.evaluate("()=>document.readyState") in ("interactive","complete"): return
            except (AssertionError,StopIteration,RuntimeError): pass
            await asyncio.sleep(.15)
        raise AssertionError("Temporary extension page not ready: "+self.name)

async def launch_browser(pw,mode,root,temp,origin):
    ext=temp/"extension"
    shutil.copytree(root/"extension",ext)
    ffmanifest=root/"variants/firefox/manifest.json"
    if mode=="firefox" and ffmanifest.exists():
        shutil.copy2(ffmanifest,ext/"manifest.json")
    manifest=json.loads((ext/"manifest.json").read_text())
    # Playwright cannot click the native toolbar popup. Substitute only this
    # capture permission for the activeTab host grant in the temporary
    # extension, as the API requires all_urls or an actual toolbar gesture.
    manifest["host_permissions"]=["<all_urls>"]
    (ext/"manifest.json").write_text(json.dumps(manifest))
    if mode=="firefox":
        # Open the real popup and manager as inactive tabs; all actions still
        # enter through their production-origin runtime message endpoints.
        with (ext/"worker.js").open("a") as f:
            f.write("""
api.tabs.onUpdated.addListener(async (tabId,change,tab)=>{
 if(change.status!=='complete'||tab.url!==%s||globalThis.__TEST_UI__)return;
 globalThis.__TEST_UI__=true;
 await api.tabs.create({url:api.runtime.getURL('popup.html'),active:false});
 await api.tabs.create({url:api.runtime.getURL('manage.html'),active:false});
});
""" % json.dumps(origin+"/fixture"))
        ctx=await pw.firefox.launch_persistent_context(str(temp/"browser"),headless=True,args=["--remote-debugging-port=9222"],
            firefox_user_prefs={"extensions.webextensions.uuids":json.dumps({EXTENSION_ID:UUID}),"extensions.autoDisableScopes":0},viewport={"width":1280,"height":720})
        async with connect("ws://127.0.0.1:9222/session",proxy=None) as ws:
            for i,(method,params) in enumerate([("session.new",{"capabilities":{}}),("webExtension.install",{"extensionData":{"type":"path","path":str(ext)}}),("session.end",{})]):
                await ws.send(json.dumps(dict(id=i,method=method,params=params)))
                r=json.loads(await asyncio.wait_for(ws.recv(),8))
                assert "error" not in r,r
        page=ctx.pages[0]
        await page.goto(origin+"/fixture")
        popup,manager=FirefoxExtensionPage("popup.html"),FirefoxExtensionPage("manage.html")
        await popup.wait_for_load_state()
        await manager.wait_for_load_state()
    else:
        ctx=await pw.chromium.launch_persistent_context(str(temp/"browser"),headless=True,channel="chromium",executable_path=os.getenv("CHROME"),
          ignore_default_args=["--disable-extensions"],args=[f"--disable-extensions-except={ext}",f"--load-extension={ext}"],viewport={"width":1280,"height":720})
        worker=next(iter(ctx.service_workers),None) or await ctx.wait_for_event("serviceworker",timeout=8000)
        extorigin=worker.url.rsplit("/",1)[0]
        page=ctx.pages[0]
        await page.goto(origin+"/fixture")
        popup=await ctx.new_page(); await popup.goto(extorigin+"/popup.html")
        manager=await ctx.new_page(); await manager.goto(extorigin+"/manage.html")
    await page.bring_to_front()
    await popup.wait_for_load_state("domcontentloaded")
    await manager.wait_for_load_state("domcontentloaded")
    return ctx,page,popup,manager

async def popup_state(popup,msg):
    return await popup.evaluate("m=>(globalThis.browser||chrome).runtime.sendMessage(m)",msg)

async def pair(popup,page,key,*,shot,video=False):
    await page.bring_to_front()
    # Bind the actual active fixture tab. Call the popup's production message API.
    for _ in range(20):
        result=await popup.evaluate("""async({key,shot,video})=>{
          const api=globalThis.browser||chrome;
          const [tab]=await api.tabs.query({active:true,currentWindow:true});
          return api.runtime.sendMessage({type:'start',tabId:tab.id,key,write:true,shot,video,native:false,extra:''});
        }""",{"key":key,"shot":shot,"video":video})
        if result.get("active"):
            print("PAIR",shot,video,flush=True)
            return result
        await asyncio.sleep(.2)
    raise AssertionError(("Pairing failed",result))

async def unpair(popup):
    await popup_state(popup,{"type":"stop"})
    await asyncio.sleep(.15)

async def listener_closed():
    # Only the dedicated fixture server uses this fixed protocol port.
    for _ in range(60):
        try:
            _,writer=await asyncio.wait_for(asyncio.open_connection("127.0.0.1",18743),.5)
            writer.close();await writer.wait_closed()
        except ConnectionRefusedError:
            return
        except (TimeoutError, ConnectionResetError):
            # A half-closed listener may reset a connection during teardown. Only refused connection proves it closed.
            pass
        await asyncio.sleep(.1)
    raise AssertionError("Session-owned TabBridge child remained alive after teardown")

async def run(args,temp):
    root=args.tabbridge.resolve()
    key="42"*32 # fixture-only key; never read or transmit the user's key
    home=temp/"home"; (home/".tabbridge").mkdir(parents=True)
    (home/".tabbridge/key").write_text(key)
    env=dict(os.environ,HOME=str(home),USERPROFILE=str(home))
    fake=FakeModel(check_schema=not args.legacy); app=web.Application(client_max_size=32*1024**2)
    app.router.add_post("/v1/chat/completions",fake.route)
    app.router.add_get("/{path:fixture|other}",lambda r:web.Response(text=PAGE,content_type="text/html"))
    runner=web.AppRunner(app,shutdown_timeout=1.0);await runner.setup()
    site=web.TCPSite(runner,"127.0.0.1",0);await site.start()
    port=site._server.sockets[0].getsockname()[1]; origin=f"http://127.0.0.1:{port}"
    logpath=temp/"keel-stderr.log"
    proc=await asyncio.create_subprocess_exec(str(args.keel.resolve()),"-data",str(temp/"data"),"-port","0","-no-open","gui",env=env,stderr=asyncio.subprocess.PIPE)
    async def drain():
        with logpath.open("wb") as f:
            while line:=await proc.stderr.readline(): f.write(line); f.flush()
    drain_task=None
    try:
        first=await asyncio.wait_for(proc.stderr.readline(),15)
        url=re.search(rb"GUI:\s*(http://[^\s]+)",first).group(1).decode()
        base,token=url.split("/#")
        drain_task=asyncio.create_task(drain())
        async with ClientSession() as http, async_playwright() as pw:
            keel=Keel(http,base,token)
            cfg=(await keel.request("state"))["config"]
            cfg["model"]={"name":"fixture","baseUrl":origin+"/v1","keyEnv":""}
            cfg["sandbox"]["trustedPeers"]=True
            cfg["mcpServers"]=[{"name":"tabbridge","transport":"stdio","command":sys.executable,"args":[str(root/"server.py")],"enabled":True,"allowModel":True,"tools":["*"],"visualCanvas":not args.legacy}]
            await keel.request("config",cfg)
            ctx,page,popup,manager=await launch_browser(pw,args.browser,root,temp,origin)
            try:
                sid=await keel.new(temp,"session A",["fixture"] if args.legacy else [])
                await keel.prompt(sid,"synthetic A")
                call=await fake.ask()
                no_attachment(call[0])
                # Authorization invariant: no screenshots without explicit shot grant.
                await pair(popup,page,key,shot=False)
                fake.tool(call,"browser_visual",{"max_width":320} if args.legacy else {})
                call=await fake.ask()
                print("DENIED",str(last_tool(call[0]))[:240],flush=True)
                no_attachment(call[0]);assert "error" in str(last_tool(call[0])).lower()
                await unpair(popup)
                await pair(popup,page,key,shot=True,video=True)
                if args.legacy:
                    fake.tool(call,"browser_visual",{"max_width":320})
                    call=await fake.ask()
                    t=last_tool(call[0]);assert "iVBOR" in str(t) or "/9j/" in str(t),str(t)[:400]
                    fake.finish(call);await keel.idle(sid)
                    print("PASS legacy real plugin to KeelTerm model loop")
                    return
                visual=lambda req,extra=None:fake.tool(req,"browser_visual",dict(max_width=1280,**(extra or {})))
                visual(call);call=await fake.ask();full=await verify_canvas(call[0],page,{"full"})
                visual(call);call=await fake.ask();still=await verify_canvas(call[0],page,{"unchanged"});assert still["frame"]==full["frame"]
                await page.evaluate("patches()");await page.wait_for_timeout(150)
                visual(call);call=await fake.ask();patch=await verify_canvas(call[0],page,{"patch","patches"});assert patch["base"]==full["frame"]
                await page.evaluate("shift()");await page.wait_for_timeout(150)
                visual(call);call=await fake.ask();motion=await verify_canvas(call[0],page,{"motion"});assert motion["base"]==patch["frame"]
                fake.tool(call,"browser_ocr",{"frame":motion["frame"],"view_id":motion["view_id"],"lang":"eng"})
                call=await fake.ask();ocr=last_tool(call[0])
                assert "TABBRIDGE" in str(ocr).upper() and "TEST" in str(ocr).upper(),str(ocr)[:500]
                report=next(d for d in nested_objects(ocr) if d.get("engine")=="tesseract-local")
                assert report["frame"]==motion["frame"] and report["view_id"]==motion["view_id"] and report["pixel_sha256"]==motion["pixel_sha256"]
                assert report["words"] and report["controls"] and report["valid_for_ms"]>0,report
                for c in report["controls"]:
                    assert c["actionability"]=="unverified" and "ref" not in c,c
                    x,y,w,h=c["css"];assert 0<=x<x+w<=1280.001 and 0<=y<y+h<=720.001,c
                exact_attachment(call[0],motion["pixel_sha256"])
                check_observation(call[0],motion["frame"],motion["view_id"])
                print("OCR",[" ".join(w["text"] for w in report["words"] if w["confidence"]>.8)[:100]],"controls",len(report["controls"]),"valid_for_ms",report["valid_for_ms"],flush=True)
                # Frame IDs alone are insufficient: changed pixels invalidate OCR
                # while the receiver still owns the exact previously observed ID.
                await page.evaluate("()=>{pen.fillStyle='#00f';pen.fillRect(0,650,40,40)}");await page.wait_for_timeout(150)
                fake.tool(call,"browser_ocr",{"frame":motion["frame"],"view_id":motion["view_id"],"lang":"eng"})
                call=await fake.ask();no_attachment(call[0]);assert "error" in str(last_tool(call[0])).lower(),"OCR accepted changed exact frame"
                visual(call);call=await fake.ask();refresh=await verify_canvas(call[0],page,{"full"})
                # Even with independent write permission, visual coordinates do
                # not grant native input; no click is sent.
                fake.tool(call,"browser_mouse",{"action":"click","x":80,"y":130,"visual_frame":refresh["frame"],"view_id":refresh["view_id"]})
                call=await fake.ask();no_attachment(call[0]);assert "error" in str(last_tool(call[0])).lower()
                # Revoke via actual management handler (not JS session state).
                r=await manager.evaluate("url=>(globalThis.browser||chrome).runtime.sendMessage({op:'set',urls:[url],enabled:false})",origin+"/fixture")
                assert not r.get("active"),r
                visual(call);call=await fake.ask();no_attachment(call[0]);assert "error" in str(last_tool(call[0])).lower()
                fake.finish(call)
                saved=await keel.idle(sid);assert "data:image/" not in json.dumps(saved) and "iVBORw0KGgo" not in json.dumps(saved),"visual image persisted"
                # Second turn: no stale attachment; explicit reauthorization after manager revoke (whether child was retained or rebuilt).
                await keel.prompt(sid,"synthetic A again")
                call=await fake.ask();no_attachment(call[0])
                r=await manager.evaluate("url=>(globalThis.browser||chrome).runtime.sendMessage({op:'set',urls:[url],enabled:true})",origin+"/fixture")
                await pair(popup,page,key,shot=True,video=True)
                visual(call);call=await fake.ask();reconnect=await verify_canvas(call[0],page,{"full"});assert reconnect["view_id"]!=full["view_id"]
                fake.tool(call,"browser_ocr",{"frame":motion["frame"],"view_id":motion["view_id"],"lang":"eng"})
                call=await fake.ask();no_attachment(call[0]);assert "error" in str(last_tool(call[0])).lower(),"Stale OCR reference accepted"
                # Navigation kills the current visual grant.
                await page.goto(origin+"/other")
                visual(call);call=await fake.ask();no_attachment(call[0]);assert "error" in str(last_tool(call[0])).lower()
                fake.finish(call);await keel.idle(sid)
                # Explicitly delete the now-unshared A session. Release its
                # opted-in stdio child as well as canvas state before B.
                await keel.request("delete",{"id":sid})
                await listener_closed()
                # Distinct session starts no canvas; fresh explicit grant and full frame.
                bid=await keel.new(temp,"session B")
                await keel.prompt(bid,"synthetic B")
                call=await fake.ask();no_attachment(call[0])
                await pair(popup,page,key,shot=True,video=True)
                visual(call);call=await fake.ask();other=await verify_canvas(call[0],page,{"full"});assert other["view_id"]!=reconnect["view_id"]
                # Adaptive producer tested through the actual model loop.
                # Chrome's sample backend is hard-capped at 1fps; native
                # tabCapture needs a true browser action grant. Check that
                # separately instead of demanding an impossible sample rate.
                if args.browser=="firefox":
                    fake.tool(call,"browser_stream",{"action":"start","backend":"sample","fps":5 if args.browser=="firefox" else 2,"ttl_s":45,"adaptive":True,"min_fps":1,"stable_ms":400,"change_threshold":0.002})
                    call=await fake.ask();no_attachment(call[0])
                    def stream_state(body):
                        for d in nested_objects(last_tool(body)):
                            if "running" in d and "target_fps" in d: return d
                        raise AssertionError(("Missing stream status",str(last_tool(body))[:500]))
                    started=stream_state(call[0]);assert started["running"],started
                    await asyncio.sleep(2.5)
                    fake.tool(call,"browser_stream",{"action":"status"});call=await fake.ask()
                    quiet=stream_state(call[0]);print("QUIET",quiet,flush=True)
                    assert quiet["stable"] and quiet["target_fps"]<=started["fps_cap"] and quiet["target_fps"]<started["fps_cap"],quiet
                    await page.evaluate("animate()")
                    await asyncio.sleep(2.8)
                    fake.tool(call,"browser_stream",{"action":"status"});call=await fake.ask()
                    busy=stream_state(call[0]);print("ACTIVE",busy,flush=True)
                    assert busy["target_fps"]>quiet["target_fps"] and not busy["stable"],busy
                    visual(call,{"source":"latest","wait_stable_ms":700,"stable_ms":400,"change_threshold":0.002})
                    call=await fake.ask();changed=await verify_canvas(call[0],page,{"full","patch","patches","motion","unchanged"},compare=False)
                    assert not changed.get("stable") and changed.get("stable_wait_timed_out"),changed
                    await page.evaluate("quiet()")
                    visual(call,{"source":"latest","wait_stable_ms":3000,"stable_ms":500,"change_threshold":0.002})
                    call=await fake.ask();stable=await verify_canvas(call[0],page,{"full","patch","patches","motion","unchanged"})
                    assert stable.get("stable") and not stable.get("stable_wait_timed_out"),stable
                    fake.tool(call,"browser_stream",{"action":"stop"})
                    call=await fake.ask();no_attachment(call[0])
                # The stream stop resets its reference. Establish an exact
                # snapshot before finishing so the next user turn can reuse it.
                visual(call);call=await fake.ask();prior=await verify_canvas(call[0],page,{"full","unchanged"})
                fake.finish(call);saved=await keel.idle(bid);assert "data:image/" not in json.dumps(saved)
                assert "tabbridge" in saved.get("visualServers",[]),"GUI does not report live session-owned visual server"
                await keel.prompt(bid,"same B, no new authorization")
                call=await fake.ask();no_attachment(call[0])
                visual(call);call=await fake.ask();reused=await verify_canvas(call[0],page,{"unchanged"})
                assert reused["frame"]==prior["frame"] and reused["view_id"]==prior["view_id"] and reused["pixel_sha256"]==prior["pixel_sha256"],(prior,reused)
                fake.finish(call);await keel.idle(bid)
                print("SAME_SESSION_TURN_REUSED",reused["frame"],flush=True)
                # C cannot inherit B's authorization while B owns the server.
                cid=await keel.new(temp,"competing C")
                await keel.prompt(cid,"C must not inherit B")
                call=await fake.ask();no_attachment(call[0])
                assert not any(t["function"]["name"].endswith("_browser_visual") for t in call[0].get("tools",[])),"Competing session received B-owned browser tool"
                fake.finish(call);await keel.idle(cid)
                # B's child is not silently closed/reassigned by C.
                await keel.prompt(bid,"B still owns, then release")
                call=await fake.ask();no_attachment(call[0])
                visual(call);call=await fake.ask();again=await verify_canvas(call[0],page,{"unchanged"});assert again["frame"]==reused["frame"]
                fake.tool(call,"browser_release")
                call=await fake.ask();no_attachment(call[0]);assert "released" in str(last_tool(call[0])).lower()
                fake.finish(call);await keel.idle(bid);await listener_closed()
                # C can now start a fresh child but has NO browser authorization.
                await keel.prompt(cid,"C new child, explicit authorization only")
                call=await fake.ask();no_attachment(call[0])
                visual(call);call=await fake.ask();no_attachment(call[0]);assert "error" in str(last_tool(call[0])).lower()
                await pair(popup,page,key,shot=True,video=False)
                visual(call);call=await fake.ask();last=await verify_canvas(call[0],page,{"full"});assert last["view_id"]!=reused["view_id"]
                # Cancel while the model request is pending; leased child exits.
                await keel.request("cancel",{"id":cid})
                await keel.idle(cid);fake.finish(call);await listener_closed()
                # The operator can also release an idle lease without invoking a model tool.
                await keel.prompt(cid,"C idle operator release")
                call=await fake.ask();no_attachment(call[0])
                await pair(popup,page,key,shot=True,video=False)
                visual(call);call=await fake.ask();await verify_canvas(call[0],page,{"full"})
                fake.finish(call);saved=await keel.idle(cid)
                assert "tabbridge" in saved.get("visualServers",[])
                await keel.request("visual/release",{"id":cid});await listener_closed()
                assert not (await keel.request("session?id="+cid)).get("visualServers",[])
                # Discovery-only model turns must not leave an unused child
                # reserved for a session. Timeout renewal is covered by Go
                # deterministic lease lifecycle tests rather than a 10min wait.
                did=await keel.new(temp,"discovery only D")
                await keel.prompt(did,"discover tools but do not use browser")
                call=await fake.ask();no_attachment(call[0])
                assert any(t["function"]["name"].endswith("_browser_visual") for t in call[0].get("tools",[])),call[0].get("tools")
                fake.finish(call);saved=await keel.idle(did);await listener_closed()
                assert not saved.get("visualServers",[]),saved.get("visualServers")
                print("MODEL SCHEMA AND UNUSED CHILD",fake.schema_checks,"requests verified; discovery-only listener closed",flush=True)
                print("PASS real "+args.browser+" plugin + KeelTerm: exact pixel canvas, OCR, grants/revoke/nav, session-owned cross-turn reuse and isolation, release/delete/cancel cleanup"+(", adaptive rate/stability" if args.browser=="firefox" else " (native tabCapture not exercised)"),flush=True)
            finally: await ctx.close()
    except BaseException:
        if logpath.exists(): print("KEEL LOG",logpath.read_text()[-4500:],file=sys.stderr)
        raise
    finally:
        if proc.returncode is None: proc.terminate();await proc.wait()
        if drain_task: await drain_task
        await runner.cleanup()

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--tabbridge",type=Path,required=True)
    p.add_argument("--keel",type=Path,required=True,help="KeelTerm executable")
    p.add_argument("--browser",choices=["firefox","chrome"],default="firefox")
    p.add_argument("--legacy",action="store_true",help="Only verify old stdio MCP connection + screenshot route")
    args=p.parse_args()
    with tempfile.TemporaryDirectory(prefix="tabbridge-keelterm-joint-") as path:
        asyncio.run(run(args,Path(path)))
