"""Optional MCP receiver. Requires Pillow. Apply result.content atomically."""
import base64
import io
import json
from PIL import Image


class FrameCanvas:
    def __init__(self):
        self.frame = self.image = None

    def apply(self, content):
        m = json.loads(content[0].text)
        w,h = m['size']
        if not (0<w<=2560 and 0<h<=2160):
            raise ValueError("Invalid dimensions")
        if m['kind']!='full':
            if m.get('base')!=self.frame or self.image is None or self.image.size!=(w,h):
                raise ValueError("Missing base. Request full frame")
            if m['kind']=='unchanged':
                return self.image
            canvas=self.image.copy()
        else:
            canvas=Image.new("RGB",(w,h))
        def valid(x,y,rw,rh):
            if not (0<=x<x+rw<=w and 0<=y<y+rh<=h):
                raise ValueError("Out of bounds")
        for op in m.get("copies",[]):
            x,y,rw,rh=op["dst"]
            sx,sy=op["src"]
            valid(x,y,rw,rh)
            valid(sx,sy,rw,rh)
            canvas.paste(self.image.crop((sx,sy,sx+rw,sy+rh)),(x,y))
        patches=m.get("patches",[m])
        if len(patches)!=len(content)-1:
            raise ValueError("Incomplete update. Request full frame")
        for p,block in zip(patches,content[1:]):
            x,y,rw,rh=p["rect"]
            valid(x,y,rw,rh)
            with Image.open(io.BytesIO(base64.b64decode(block.data,validate=True))) as tile:
                if tile.size!=(rw,rh):
                    raise ValueError("Patch size mismatch")
                canvas.paste(tile.convert("RGB"),(x,y))
        self.image,self.frame=canvas,m['frame']
        return self.image
