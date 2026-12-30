"""Local deterministic protocol and OCR tests; no external page access."""
import asyncio
import base64
import hashlib
import io
import json
import os
import random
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

    def test_negotiated_pixel_and_effective_alpha_limits(self):
        frame,view=map(str,[uuid4(),uuid4()])
        image=Image.new("RGB",(8,6),(12,34,56))
        meta=dict(visual_protocol=1,view_id=view,frame=frame,base=None,kind="full",format="png",
                  size=[8,6],region=[0,0,8,6],viewport=[8,6],rect=[0,0,8,6],pixel_sha256=digest(image))
        canvas=FrameCanvas();canvas.apply([text(meta),block(image)])
        with self.assertRaisesRegex(ValueError,"Negotiated pixel limit"):
            canvas.apply([text({**meta,"size":[2000,1200],"rect":[0,0,2000,1200]})])
        self.assertEqual(canvas.frame,frame)
        palette=Image.new("P",(8,6),0);palette.putpalette([12,34,56]+[0,0,0]*255)
        assert palette.convert("RGB").tobytes()==image.tobytes()
        def png_block(im,**options):
            buf=io.BytesIO();im.save(buf,format="PNG",**options)
            return ImageContent(type="image",mimeType="image/png",data=base64.b64encode(buf.getvalue()).decode())
        # Opaque palette image is valid; tRNS applies alpha even without an A band.
        canvas.apply([text(meta),png_block(palette)])
        for b in [png_block(palette,transparency=0),png_block(image,transparency=(12,34,56)),
                  png_block(Image.new("RGBA",image.size,(12,34,56,80)))]:
            with self.assertRaisesRegex(ValueError,"Nonopaque"):
                canvas.apply([text(meta),b])
            with self.assertRaisesRegex(ValueError,"Nonopaque"):
                ocr.frame_image({**meta,"image":b.data},frame,view)
            self.assertEqual(canvas.image.tobytes(),image.tobytes())
        canvas.apply([text(meta),png_block(Image.new("RGBA",image.size,(12,34,56,255)))])
        self.assertEqual(canvas.image.tobytes(),image.tobytes())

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

    def test_confidence_ranked_cap_and_unicode_index(self):
        header="level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
        def row(line,text,conf,x=25):
            return f"5\t1\t1\t1\t{line}\t1\t{x}\t30\t18\t18\t{conf}\t{text}\n"
        # High-confidence labels after a long low-confidence noise run must survive
        # the count cap. Preserve low-confidence OCR samples, but not as inferred controls.
        noise="".join(row(i+1,"noise",5) for i in range(300))
        tail=row(500,"Open",97)+row(500,"gibberish",12,150)+row(501,"搜索",95)+row(502,"開く",91)+row(503,"+",98)
        words,truncated=ocr.parse_words(header+noise+tail,320,120)
        self.assertTrue(truncated);self.assertEqual(len(words),ocr.MAX_WORDS)
        self.assertTrue(any(w["text"]=="noise" and w["confidence"]==.05 for w in words))
        self.assertEqual([w["text"] for w in words if w["confidence"]>.90],["Open","搜索","開く","+"])
        image=Image.new("RGB",(320,120),"white")
        controls=ocr.control_index(image,words,[0,0,320,120])
        self.assertEqual({c["label"] for c in controls},{"Open","搜索","開く"})
        self.assertTrue(all(c["actionability"]=="unverified" for c in controls))
        # A visually detected box with a punctuation-only label must survive.
        ImageDraw.Draw(image).rectangle((8,8,80,80),outline="black",width=3)
        symbol=[dict(text="+",confidence=.98,rect=[25,30,18,18],_group=(1,1,1))]
        self.assertTrue(any(c["label"]=="+" and "rectangle" in c["evidence"] for c in ocr.control_index(image,symbol,[0,0,320,120])))

    def test_noisy_actual_ocr_index_recall(self):
        image=Image.new("RGB",(1280,720),"white")
        pen=ImageDraw.Draw(image);font=ImageFont.load_default(size=48)
        pen.text((60,50),"TABBRIDGE TEST",font=font,fill="black")
        pen.rectangle((47,104,247,174),outline="black",width=3)
        pen.text((60,115),"START",font=font,fill="black")
        noise=random.Random(42).randbytes(1000*380*3)
        image.paste(Image.frombytes("RGB",(1000,380),noise),(0,200))
        frame,view=map(str,[uuid4(),uuid4()])
        data=dict(frame=frame,view_id=view,region=[0,0,1280,720],viewport=[1280,720],
                  size=list(image.size),image=encode(image),pixel_sha256=digest(image))
        report=asyncio.run(ocr.analyze(ocr.require_engine(),data,frame,view,"eng",11))
        raw=" ".join(w["text"] for w in report["words"]).upper()
        index=" ".join(c["label"] for c in report["controls"]).upper()
        labels=("TABBRIDGE","TEST","START")
        assert all(label in raw and label in index for label in labels),(raw[:500],index[:500])
        # Noise remains visible as bounded raw evidence, but must not saturate the index.
        self.assertLess(len(report["controls"]),40,report["controls"][:10])
        print("Noisy OCR fixture:",len(report["words"]),"raw words,",len(report["controls"]),"candidates,",sum(label in index for label in labels),"/3 true labels")

    def test_bidi_guard_uses_distinct_verify_op(self):
        from server import Bridge
        async def scenario():
            bridge=Bridge();bridge.peer=object()
            ops=[];dispatched=[]
            async def request(ws,op,args):
                ops.append(op)
                if op=="visual_mouse":
                    return {"backend":"bidi","marker":args["marker"],"url":"http://fixture.invalid/"}
                if op=="visual_verify":
                    raise RuntimeError("Legacy verification operation unsupported")
                if op=="verify":
                    raise AssertionError("Guarded mouse must not downgrade")
                return True
            async def native_check(op,args,result,verify):
                await verify()
                dispatched.append(op)
            bridge.request=request
            with patch("server.native.dispatch",side_effect=native_check):
                with self.assertRaisesRegex(RuntimeError,"Legacy verification"):
                    await bridge.call("mouse",action="click",x=4,y=5,visual_frame=str(uuid4()),view_id=str(uuid4()))
            self.assertEqual(ops,["visual_mouse","visual_verify","cleanup"])
            self.assertEqual(dispatched,[])
        asyncio.run(scenario())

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
