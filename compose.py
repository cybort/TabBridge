"""MCP visual receiver. Atomically compose validated full/patch/motion content."""
import base64
import hashlib
import io
import json
import re

from PIL import Image

UUID = re.compile(r"^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$")
HASH = re.compile(r"^[a-f0-9]{64}$")

def opaque_rgb(image):
    """Check effective alpha, including PNG palette or color-key tRNS."""
    if image.mode=="RGB" and "transparency" not in image.info:
        return image.copy()
    rgba=image.convert("RGBA")
    if rgba.getchannel("A").getextrema()!=(255,255):
        raise ValueError("Nonopaque image")
    return rgba.convert("RGB")


class FrameCanvas:
    def __init__(self):
        self.frame = self.image = self.view_id = None

    def apply(self, content):
        if not content or content[0].type!="text" or len(content[0].text)>128*1024:
            raise ValueError("Missing frame metadata")
        m = json.loads(content[0].text)
        w,h = m['size']
        if any(type(v) is not int for v in (w,h)) or not (0<w<=2560 and 0<h<=2160 and w*h<=4_000_000):
            raise ValueError("Invalid dimensions")
        kind=m['kind']
        if kind not in {"full","patch","patches","motion","unchanged"}:
            raise ValueError("Unknown frame kind")
        negotiated=type(m.get("visual_protocol")) is int and m.get("visual_protocol")==1
        if "visual_protocol" in m and not negotiated:
            raise ValueError("Unsupported visual protocol")
        if negotiated:
            if w*h>2_200_000:
                raise ValueError("Negotiated pixel limit exceeded")
            if not UUID.fullmatch(m.get("view_id","")) or not UUID.fullmatch(m.get("frame","")) or not HASH.fullmatch(m.get("pixel_sha256","")):
                raise ValueError("Invalid negotiated frame identity")
            if m.get("format")!="png":
                raise ValueError("Negotiated frames require PNG")
        if kind!='full':
            if m.get('base')!=self.frame or self.image is None or self.image.size!=(w,h) or negotiated and m.get("view_id")!=self.view_id:
                raise ValueError("Missing base. Request full frame")
            if kind=='unchanged':
                if m['frame']!=self.frame or len(content)!=1 or m.get("copies") or m.get("patches"):
                    raise ValueError("Invalid unchanged frame")
                if negotiated and hashlib.sha256(self.image.tobytes()).hexdigest()!=m["pixel_sha256"]:
                    raise ValueError("Frame hash mismatch")
                return self.image
            canvas=self.image.copy()
        else:
            if m.get("base") is not None or m.get("rect")!=[0,0,w,h] or m.get("copies") or m.get("patches"):
                raise ValueError("Invalid full frame")
            canvas=Image.new("RGB",(w,h))
        def valid(x,y,rw,rh):
            if any(type(v) is not int for v in (x,y,rw,rh)) or not (0<=x<x+rw<=w and 0<=y<y+rh<=h):
                raise ValueError("Out of bounds")
        copies=m.get("copies",[])
        if len(copies)>64 or copies and kind!="motion":
            raise ValueError("Invalid copies")
        for op in copies:
            x,y,rw,rh=op["dst"]
            sx,sy=op["src"]
            valid(x,y,rw,rh)
            valid(sx,sy,rw,rh)
            canvas.paste(self.image.crop((sx,sy,sx+rw,sy+rh)),(x,y))
        patches=m.get("patches",[m])
        if len(patches)!=len(content)-1 or len(patches)>12 or not patches and kind!="motion":
            raise ValueError("Incomplete update. Request full frame")
        if kind=="patch" and len(patches)!=1 or kind=="patches" and len(patches)<2:
            raise ValueError("Invalid patch count")
        size=0
        for index,(p,block) in enumerate(zip(patches,content[1:])):
            if "patches" in m and p.get("index")!=index:
                raise ValueError("Patch index mismatch")
            x,y,rw,rh=p["rect"]
            valid(x,y,rw,rh)
            if block.type!="image" or block.mimeType!=f"image/{m.get('format','jpeg')}":
                raise ValueError("Image type mismatch")
            cap=5*1024*1024 if negotiated else 12*1024*1024
            if len(block.data)>((cap+2)//3)*4:
                raise ValueError("Image payload exceeds limit")
            decoded=base64.b64decode(block.data,validate=True)
            size+=len(decoded)
            if size>cap:
                raise ValueError("Image payload exceeds limit")
            with Image.open(io.BytesIO(decoded),formats=("PNG",) if negotiated else ("PNG","JPEG")) as tile:
                if tile.size!=(rw,rh):
                    raise ValueError("Patch size mismatch")
                canvas.paste(opaque_rgb(tile) if negotiated else tile.convert("RGB"),(x,y))
        if negotiated and hashlib.sha256(canvas.tobytes()).hexdigest()!=m["pixel_sha256"]:
            raise ValueError("Frame hash mismatch. Request full frame")
        self.image,self.frame,self.view_id=canvas,m['frame'],m.get("view_id")
        return self.image
