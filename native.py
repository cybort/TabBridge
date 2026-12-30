"""Firefox WebDriver BiDi. Only fixed, validated input operations are forwarded."""
import asyncio
import json
import secrets
from contextlib import suppress, asynccontextmanager
from websockets.asyncio.client import connect

SPECIAL = dict(zip(
    "Backspace Tab Enter Escape Space PageUp PageDown End Home ArrowLeft ArrowUp ArrowRight ArrowDown Delete".split(),
    [8, 9, 7, 0x1b, 32, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2e]))
BIDI_KEYS = dict(zip(SPECIAL, [chr(0xe000 + i) for i in
                              (3,4,7,12,13,14,15,16,17,18,19,20,21,23)]))


def actions(op, a):
    if op == "key":
        value = BIDI_KEYS.get(a["key"], a["key"])
        parts = []
        if a["shift"]:
            parts.append(dict(type="keyDown", value="\ue008"))
        parts.extend(dict(type=t, value=value) for t in ("keyDown", "keyUp"))
        if a["shift"]:
            parts.append(dict(type="keyUp", value="\ue008"))
        return dict(type="key", id="keyboard", actions=parts)
    def point(x, y, duration=0):
        return dict(type="pointerMove", x=x, y=y, duration=duration, origin="viewport")
    if a["action"] == "wheel":
        return dict(type="wheel", id="wheel", actions=[dict(
            type="scroll", x=a["x"], y=a["y"], deltaX=0, deltaY=a["dy"], origin="viewport")])
    parts = [point(a["x"], a["y"])]
    if a["action"] != "move":
        for _ in range(2 if a["action"] == "double" else 1):
            parts.append(dict(type="pointerDown",button=0))
            if a["action"] == "drag":
                parts.append(point(a["end_x"], a["end_y"], 200))
            parts.append(dict(type="pointerUp",button=0))
    return dict(type="pointer", id="mouse", parameters={"pointerType":"mouse"}, actions=parts)


@asynccontextmanager
async def channel():
    async with connect("ws://127.0.0.1:9222/session", proxy=None,
                                        open_timeout=2, close_timeout=1) as socket:
        seq = 0
        async def rpc(method, **params):
            nonlocal seq
            seq += 1
            await socket.send(json.dumps(dict(id=seq, method=method, params=params)))
            while True:
                reply = json.loads(await socket.recv())
                if reply.get("id") == seq:
                    if "error" in reply:
                        raise RuntimeError(reply["error"])
                    return reply["result"]

        await rpc("session.new", capabilities={"alwaysMatch":{"unhandledPromptBehavior":{"default":"ignore"}}})
        try:
            yield rpc
        finally:
            with suppress(Exception):
                await asyncio.wait_for(rpc("session.end"),2)


async def dispatch(op,args,result,verify):
    async with asyncio.timeout(8),channel() as rpc:
        await perform(rpc,op,args,result,verify)


async def perform(rpc,op,args,result,verify):
    # Match the extension's current top document by a short-lived random attribute.
    token = result["marker"]
    if len(token) != 32 or not secrets.compare_digest(token, args["marker"]):
        raise RuntimeError("Document challenge rejected")
    tree = await rpc("browsingContext.getTree", maxDepth=0)
    candidates = [c["context"] for c in tree["contexts"] if c["url"] == result["url"]]
    async def matches(context):
        answer = await rpc("script.evaluate", target={"context":context, "sandbox":"TabBridge"},
            expression="document.hasFocus() && document.documentElement.getAttribute('data-tabbridge-"+token+"') === '1'",
            awaitPromise=False)
        return answer.get("result",{}).get("value") is True
    found = [c for c in candidates if await matches(c)]
    if len(found)!=1:
        raise RuntimeError("No unique focused Firefox document")
    ctx = found[0]
    await verify()
    if not await matches(ctx):
        raise RuntimeError("Focus changed")
    try:
        await rpc("input.performActions", context=ctx, actions=[actions(op,args)])
    finally:
        with suppress(Exception):
            await asyncio.wait_for(rpc("input.releaseActions", context=ctx),2)
