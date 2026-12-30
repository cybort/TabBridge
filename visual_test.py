"""Local deterministic protocol and OCR tests; no external page access."""
import asyncio
import base64
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from mcp.types import ImageContent, TextContent
from PIL import Image, ImageDraw, ImageFont
import ocr
from compose import FrameCanvas

def digest(image): return hashlib.sha256(image.tobytes()).hexdigest()
def encode(image):
    buf=io.BytesIO()
    image.save(buf,format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")
def block(image): return ImageContent(type="image", mimeType="image/png",data=encode(image))
def text(meta): return TextContent(type="text",text=json.dumps(meta))

class Visual(unittest.TestCase):
    def test_composition_and_atomic_hash(self):
        view,first,second=map(str,[uuid4(),uuid4(),uuid4()])
        source=Image.new("RGB",(80,64),"white")
        draw=ImageDraw.Draw(source)
        draw.rectangle((5,5,20,20),fill="red")
        draw.rectangle((30,5,46,22),fill="blue")
        full={"visual_protocol":1,"view_id":view,"frame":first,"base":None,"kind":"full","format":"png",
            "size":[80,64],"region":[100,200,160,128],"viewport":[300,400],"rect":[0,0,80,64],"pixel_sha256":digest(source)}
        canvas=FrameCanvas();canvas.apply([text(full),block(source)])
        # Two copies must both use the immutable old raster. Second overlaps first destination.
        target=source.copy()
        target.paste(source.crop((4,4,22,22)),(28,4))
        target.paste(source.crop((28,4,46,22)),(6,26))
        patchimg=Image.new("RGB",(6,7),"green")
        target.paste(patchimg,(73,50))
        motion={**full,"kind":"motion","frame":second,"base":first,"pixel_sha256":digest(target),
            "copies":[{"src":[4,4],"dst":[28,4,18,18]},{"src":[28,4],"dst":[6,26,18,18]}],
            "patches":[{"index":0,"rect":[73,50,6,7]}]}
        motion.pop("rect")
        for bad in ({**motion,"pixel_sha256":"0"*64},{**motion,"view_id":str(uuid4())},
                    {**motion,"copies":[{"src":[75,4],"dst":[28,4,18,18]}]}):
            with self.assertRaises(ValueError): canvas.apply([text(bad),block(patchimg)])
            self.assertEqual(canvas.frame,first)
            self.assertEqual(canvas.image.tobytes(),source.tobytes())
        canvas.apply([text(motion),block(patchimg)])
        self.assertEqual(canvas.image.tobytes(),target.tobytes())
        unchanged={k:v for k,v in motion.items() if k not in ("copies","patches")}
        unchanged.update(kind="unchanged",base=second)
        self.assertEqual(canvas.apply([text(unchanged)]).tobytes(),target.tobytes())
        with self.assertRaises(ValueError):canvas.apply([text(unchanged),block(patchimg)])

    def test_bounded_tsv_and_rectangle_index(self):
        header="level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
        row="5\t1\t1\t1\t1\t1\t20\t30\t80\t18\t96\tOPEN\n"
        words,truncated=ocr.parse_words(header+row*400,320,120)
        self.assertTrue(truncated)
        self.assertEqual(len(words),ocr.MAX_WORDS)
        image=Image.new("RGB",(320,120),"white")
        ImageDraw.Draw(image).rectangle((8,8,160,80),outline="black",width=3)
        controls=ocr.control_index(image,words[:1],[50,100,640,240])
        self.assertTrue(any("rectangle" in c["evidence"] for c in controls),controls)
        self.assertTrue(all(c["actionability"]=="unverified" and "ref" not in c for c in controls))
        self.assertEqual(ocr.css_rect([20,30,80,18],image.size,[50,100,640,240]),[90,160,160,36])
        with patch("ocr.shutil.which",return_value=None), self.assertRaisesRegex(RuntimeError,"install Tesseract"):
            ocr.require_engine()

    @unittest.skipUnless(os.name=="posix","executable fixture requires POSIX shebang")
    def test_ocr_cancel_and_output_bound(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as path:
                root=Path(path);stub=root/"fake-ocr";pid_file=root/"pid"
                stub.write_text(f"#!{sys.executable}\nimport os,time\nopen({str(pid_file)!r},'w').write(str(os.getpid()))\ntime.sleep(30)\n")
                stub.chmod(0o700)
                task=asyncio.create_task(ocr.recognize(str(stub),b"fixture","eng",11))
                async with asyncio.timeout(2):
                    while not pid_file.exists():await asyncio.sleep(.01)
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):await task
                pid=int(pid_file.read_text())
                with self.assertRaises(ProcessLookupError):os.kill(pid,0)
                # Excess output must fail and terminate rather than block on a full pipe.
                stub.write_text(f"#!{sys.executable}\nimport sys,time\nsys.stdout.buffer.write(b'x'*{ocr.MAX_TSV+65536});sys.stdout.flush();time.sleep(30)\n")
                async with asyncio.timeout(2):
                    with self.assertRaisesRegex(RuntimeError,"output exceeded"):
                        await ocr.recognize(str(stub),b"fixture","eng",11)
        asyncio.run(scenario())

    def test_actual_local_tesseract(self):
        image=Image.new("RGB",(640,180),"white")
        pen=ImageDraw.Draw(image);pen.rectangle((20,18,620,162),outline="black",width=4)
        pen.text((50,55),"OPEN PANEL",font=ImageFont.load_default(size=54),fill="black")
        frame,view=map(str,[uuid4(),uuid4()])
        data=dict(frame=frame,view_id=view,region=[100,200,320,90],viewport=[900,700],size=list(image.size),image=encode(image),pixel_sha256=digest(image))
        report=asyncio.run(ocr.analyze(ocr.require_engine(),data,frame,view,"eng",6))
        self.assertIn("OPEN"," ".join(w["text"] for w in report["words"]).upper())
        self.assertEqual(report["pixel_sha256"],digest(image))
        self.assertTrue(report["controls"])
        print("Local OCR fixture:",len(report["words"]),"words,",len(report["controls"]),"candidates,",report["ocr_ms"],"ms")
        with self.assertRaisesRegex(ValueError,"hash"):
            ocr.frame_image({**data,"pixel_sha256":"0"*64},frame,view)

if __name__=="__main__": unittest.main()
