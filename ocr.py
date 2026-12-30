"""Bounded, local visual OCR and candidate indexing; never retain screenshots on disk."""
import asyncio
import base64
import csv
import hashlib
import io
import os
import shutil
from collections import defaultdict
from time import perf_counter

from PIL import Image
from compose import opaque_rgb

MAX_PIXELS = 2_200_000
MAX_PNG = 5 * 1024 * 1024
MAX_WORDS = 250
MAX_CHARS = 16_000
MAX_TSV = 512 * 1024


def require_engine():
    executable = shutil.which("tesseract")
    if not executable:
        raise RuntimeError("Local OCR unavailable: install Tesseract 5 and desired traineddata on this machine")
    return executable


def frame_image(data, frame, view_id):
    if data.get("frame") != frame or data.get("view_id") != view_id:
        raise RuntimeError("Visual frame identity changed; observe again")
    w, h = data["size"]
    if not (0 < w <= 2560 and 0 < h <= 2160 and w*h <= MAX_PIXELS):
        raise ValueError("OCR frame exceeds dimension limit")
    raw = data.get("image")
    if not isinstance(raw, str) or len(raw) > (MAX_PNG+2)//3*4:
        raise ValueError("OCR image exceeds payload limit")
    png = base64.b64decode(raw, validate=True)
    if len(png) > MAX_PNG:
        raise ValueError("OCR image exceeds payload limit")
    with Image.open(io.BytesIO(png), formats=("PNG",)) as original:
        if original.size != (w, h):
            raise ValueError("OCR image dimensions do not match visual frame")
        image = opaque_rgb(original)
    if hashlib.sha256(image.tobytes()).hexdigest() != data.get("pixel_sha256"):
        raise ValueError("OCR image hash does not match visual frame")
    return png, image


async def recognize(executable, png, lang, psm):
    # Trusted user-installed binary only; no shell, temporary files, downloads or URL arguments.
    env = dict(os.environ, OMP_THREAD_LIMIT="2")
    proc = await asyncio.create_subprocess_exec(executable, "stdin", "stdout", "-l", lang,
        "--psm", str(psm), "tsv", stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, env=env)
    async def read_limited():
        output = bytearray()
        while chunk := await proc.stdout.read(65536):
            output.extend(chunk)
            if len(output) > MAX_TSV:
                raise RuntimeError("Local OCR output exceeded the limit")
        return bytes(output)
    async def write_input():
        try:
            proc.stdin.write(png)
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            proc.stdin.close()
    reader = asyncio.create_task(read_limited())
    writer = asyncio.create_task(write_input())
    try:
        async with asyncio.timeout(5):
            output, _ = await asyncio.gather(reader, writer)
            code = await proc.wait()
        if code:
            raise RuntimeError("Local OCR failed: check installed Tesseract and requested language packs")
        return output.decode("utf-8", errors="replace")
    except TimeoutError as exc:
        raise RuntimeError("Local OCR timed out; choose a smaller region or fewer languages") from exc
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        reader.cancel()
        writer.cancel()
        await asyncio.gather(reader, writer, return_exceptions=True)
        # Child is terminated; drain at most the bounded pipe/reader buffers so wait
        # cannot hang waiting for pipe EOF after output-limit or timeout cancellation.
        await proc.stdout.read()
        await proc.wait()


def parse_words(tsv, width, height):
    # TSV itself has a strict byte bound. Rank valid words by confidence before
    # applying count/character caps so noise earlier in page order cannot
    # displace a high-confidence label later in the image. Return reading order.
    candidates=[]
    for ordinal,row in enumerate(csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE)):
        try:
            if int(row["level"]) != 5:
                continue
            text = (row["text"] or "").strip()[:300]
            conf = float(row["conf"])
            rect = [int(row[k]) for k in ("left", "top", "width", "height")]
            x,y,w,h = rect
            group = tuple(int(row[k]) for k in ("block_num", "par_num", "line_num"))
        except (ValueError, KeyError, TypeError):
            continue
        if not text or not (0 <= conf <= 100 and 0 <= x < x+w <= width and 0 <= y < y+h <= height):
            continue
        candidates.append((ordinal,conf,dict(text=text,confidence=round(conf/100,3),rect=rect,_group=group)))
    selected=[];chars=0
    for ordinal,_,word in sorted(candidates,key=lambda item:(-item[1],item[0])):
        if len(selected)>=MAX_WORDS:
            break
        if chars+len(word["text"])>MAX_CHARS:
            continue
        selected.append((ordinal,word));chars+=len(word["text"])
    return [word for _,word in sorted(selected,key=lambda item:item[0])],len(selected)<len(candidates)


def css_rect(rect, size, region):
    x,y,w,h = rect
    sw,sh = size
    rx,ry,rw,rh = region
    return [round(v,3) for v in (rx+x*rw/sw,ry+y*rh/sh,w*rw/sw,h*rh/sh)]


def overlap(a,b):
    ax,ay,aw,ah = a
    bx,by,bw,bh = b
    intersection=max(0,min(ax+aw,bx+bw)-max(ax,bx))*max(0,min(ay+ah,by+bh)-max(ay,by))
    return intersection/(aw*ah+bw*bh-intersection) if intersection else 0


def rect_candidates(image):
    """Heuristic: paired horizontal contrast edges with supporting vertical borders.
    Bound pixel work via 640x360 thumbnail and cap all candidate lists.
    """
    ow,oh=image.size
    gray=image.convert("L")
    gray.thumbnail((640,360), Image.Resampling.BILINEAR)
    w,h=gray.size
    if w<24 or h<16:
        return []
    px=gray.tobytes()
    rows=[]
    for y in range(1,h):
        runs=[]
        start=None
        for x in range(w):
            strong=abs(px[y*w+x]-px[(y-1)*w+x])>=28
            if strong and start is None:
                start=x
            if start is not None and (not strong or x==w-1):
                end=x+(1 if strong else 0)
                if 18 <= end-start <= min(w-2,360):
                    runs.append((start,end))
                start=None
        if runs:
            # Longest edges first keeps search bounded for highly textured images.
            rows.extend((y,x,e) for x,e in sorted(runs,key=lambda r:r[1]-r[0],reverse=True)[:8])
    top=sorted(rows,key=lambda r:r[2]-r[1],reverse=True)[:400]
    result=[]
    for y,x,e in top:
        if len(result)>=80:
            break
        for by,bx,be in top:
            dy=by-y
            if not (9<=dy<=min(130,h-2) and abs(bx-x)<=3 and abs(be-e)<=3):
                continue
            if not (1<=x and e<w-1):
                continue
            def support(col):
                good=0
                for yy in range(y,by):
                    at=yy*w+col
                    good += max(abs(px[at]-px[at-1]),abs(px[at+1]-px[at]))>=23
                return good/dy
            if min(support(x),support(e))<.65:
                continue
            l=round(x*ow/w);t=round(y*oh/h);r=round(e*ow/w);b=round(by*oh/h)
            rect=[l,t,r-l,b-t]
            if rect[2]<=0 or rect[3]<=0 or any(overlap(rect,other)>.65 for other in result):
                continue
            result.append(rect)
            break
    return sorted(result,key=lambda r:(r[1],r[0]))


def control_index(image, words, region):
    """Return observation candidates, not DOM refs or a click prediction."""
    controls=[]
    boxed_words=set()
    for rect in rect_candidates(image):
        x,y,w,h=rect
        inside=[i for i,word in enumerate(words) if x<=word["rect"][0]+word["rect"][2]/2<=x+w and
                y<=word["rect"][1]+word["rect"][3]/2<=y+h]
        boxed_words.update(inside)
        controls.append(dict(rect=rect, label=" ".join(words[i]["text"] for i in inside)[:300],
                             evidence="contrast_rectangle+ocr" if inside else "contrast_rectangle",
                             actionability="unverified"))
    # For inferred *unboxed* control labels only, reject mostly noisy OCR tokens
    # and standalone punctuation. Raw words remain available with confidence,
    # and genuine rectangle evidence survives even if unlabeled/symbol-only.
    # Filter individual words, not the entire line, to retain useful mixed lines.
    groups=defaultdict(list)
    for i,word in enumerate(words):
        if i not in boxed_words and word["confidence"]>=.6 and any(ch.isalnum() for ch in word["text"]):
            groups[word["_group"]].append(word)
    for group in groups.values():
        if len(controls)>=120:
            break
        x=min(word["rect"][0] for word in group);y=min(word["rect"][1] for word in group)
        r=max(word["rect"][0]+word["rect"][2] for word in group)
        b=max(word["rect"][1]+word["rect"][3] for word in group)
        controls.append(dict(rect=[x,y,r-x,b-y],label=" ".join(word["text"] for word in group)[:300],
                             evidence="ocr_text",actionability="unverified"))
    controls.sort(key=lambda c:(c["rect"][1],c["rect"][0]))
    for index,item in enumerate(controls):
        item.update(index=index,css=css_rect(item["rect"],image.size,region))
    return controls


async def analyze(executable, data, frame, view_id, lang, psm):
    start=perf_counter()
    png,image=frame_image(data,frame,view_id)
    tsv=await recognize(executable,png,lang,psm)
    words,truncated=parse_words(tsv,*image.size)
    # Control extraction is bounded CPU work; no stored OCR cache or image.
    controls=control_index(image,words,data["region"])
    for word in words:
        word.pop("_group")
        word["css"]=css_rect(word["rect"],image.size,data["region"])
    return dict(frame=frame,view_id=view_id,pixel_sha256=data["pixel_sha256"],region=data["region"],
        size=data["size"],viewport=data["viewport"],engine="tesseract-local",lang=lang,
        words=words,controls=controls,truncated=truncated,ocr_ms=round((perf_counter()-start)*1000))
