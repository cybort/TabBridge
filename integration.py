"""Real stdio and WebSocket with simulated Chrome APIs and DOM."""
import asyncio, json, os, shutil, sys, tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parent

async def test(temp):
    env = dict(os.environ, HOME=str(temp),USERPROFILE=str(temp))
    cmd = [sys.executable,str(ROOT/'server.py')]
    setup = await asyncio.create_subprocess_exec(*cmd,'--setup',env=env,stdout=asyncio.subprocess.DEVNULL)
    assert await setup.wait()==0
    token = (temp/'.tabbridge/key').read_text()
    config = StdioServerParameters(command=cmd[0],args=cmd[1:],env=env)
    async with stdio_client(config) as streams, ClientSession(*streams) as client:
        await client.initialize()
        assert len((await client.list_tools()).tools)==14
        async def call(op, fail=False, **args):
            result=await client.call_tool('browser_'+op,args)
            assert result.isError==fail, result.content[0].text[:300]
            if not fail: return result.content[0].data if op=='screenshot' else json.loads(result.content[0].text)
        await call('snapshot',True)
        proc=await asyncio.create_subprocess_exec("node","mock.cjs",cwd=ROOT,stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE)
        async def ui(kind="status",**kw):
            proc.stdin.write((json.dumps(dict(type=kind,**kw))+"\n").encode())
            return json.loads(await asyncio.wait_for(proc.stdout.readline(),8))
        assert not (await ui('start',key='0'*64))['active']
        assert (await ui('start',key=token))['active']
        snap=await call('snapshot')
        assert 'DO_NOT_SEND' not in str(snap) and len(snap['controls'])==3
        await call('click',True,ref=snap['controls'][2]['ref'])
        await call('screenshot',True)
        await call('visual',True)
        await call('stream',True,action='start')
        await call('key',True,key='a')
        key={'action':'key','key':'a','when':[{'kind':'dom','selector':'button','state':'visible'}]}
        assert not (await call('batch',steps=[key]))['ok']
        await ui('stop')
        await asyncio.sleep(.1)
        assert (await ui('start',write=True,native=True))['active']
        color={'kind':'pixel','x':10,'y':10,'rgb':[0,0,0]}
        denied=await call('batch',steps=[key,{**key,'when':[color]}])
        assert denied['phase']=='preflight' and not denied['dispatched'] and not (await ui())['log']
        await ui('stop')
        await asyncio.sleep(.1)
        assert (await ui('start',write=True,shot=True,native=True))['active']
        async def ref(i): return (await call('snapshot'))['controls'][i]['ref']
        old=await ref(2)
        await call('fill',ref=await ref(0),text='hello')
        assert (await ui())['input']=='hello'
        await call('click',True,ref=old)
        await call('select',ref=await ref(1),index=1)
        assert (await ui())['select']=='B'
        old=await ref(2)
        await ui('change')
        await call('click',True,ref=old)
        await call('click',ref=await ref(2))
        assert (await ui())['button']=='done'
        assert (await call('scroll',dy=300))['scrollY']==300
        assert (await call('screenshot')).startswith('/9j/')
        # Older paired extensions must reject a guarded input without ever seeing a
        # plaintext mouse command they could execute without the new fields.
        from uuid import uuid4
        stale={'visual_frame':str(uuid4()),'view_id':str(uuid4())}
        await ui('legacy',enabled=True)
        before=len((await ui())['log'])
        await call('mouse',True,action='click',x=20,y=20,**stale)
        assert len((await ui())['log'])==before
        await ui('stop');await asyncio.sleep(.1)
        assert (await ui('start',write=True,shot=True,native=True))['active']
        await call('mouse',True,action='click',x=20,y=20,**stale)
        assert len((await ui())['log'])==before
        await ui('legacy',enabled=False)
        await call('key',key='Enter')
        await call('mouse',action='drag',x=2,y=3,end_x=50,end_y=80)
        log=(await ui())['log']
        assert log[0][1]=='keyDown' and log[-1][1]=='mouseReleased'
        bad={**key,'when':[{'kind':'page','title_contains':'unavailable'}]}
        r=await call('batch',steps=[key,bad,key])
        assert r['dispatched']==[0] and r['stopped_at']==1 and r['phase']=='before',r
        assert len((await ui())['log'])==len(log)+2
        r=await call('batch',steps=[{**key,'after':bad['when']},key])
        assert r['dispatched']==[0] and r['phase']=='after',r
        await call('batch',True,steps=[key,{**key,'when':[]}])
        await call('batch',True,steps=[key,{**key,'eval':'x'}])
        assert len((await ui())['log'])==len(log)+4
        await call('release')
        await asyncio.sleep(.1)
        await call('snapshot',True)
        assert (await ui('start'))['active']
        info=await ui(op='list')
        assert info['active']=='http://127.0.0.1/fixture' and len(info['rules'])==1
        await ui(op='set',urls=[info['active']],enabled=False)
        await asyncio.sleep(.1)
        await call('snapshot',True)
        assert not (await ui('start'))['active']
        await ui(op='set',urls=[info['active']],enabled=True)
        assert (await ui('start'))['active']
        await ui('reload')
        await asyncio.sleep(.1)
        await call('snapshot',True)
        proc.terminate()
        await proc.wait()
        print("PASS: MCP, pairing, read-only, snapshot, stale refs, fill, select, click, scroll, release, reload")

with tempfile.TemporaryDirectory() as tmp:
    asyncio.run(test(Path(tmp)))
