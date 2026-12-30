"""Test the offscreen video consumer with real MediaStream frames in Firefox.
Chrome extension APIs and the tab video source are replaced for this isolated test.
"""
from pathlib import Path
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser=p.firefox.launch()
    page=browser.new_page()
    page.set_content('<canvas width="320" height="160"></canvas>')
    page.evaluate("""()=>{
      window.chrome={runtime:{onMessage:{addListener:f=>window.listener=f},id:'test',sendMessage:async()=>{}}};
      const c=document.querySelector('canvas'),ctx=c.getContext('2d');
      window.media=c.captureStream(20);
      let i=0;
      setInterval(()=>{ctx.fillStyle=i++%2?'blue':'yellow';ctx.fillRect(0,0,320,160);},60);
      Object.defineProperty(navigator,'mediaDevices',{value:{getUserMedia:async()=>window.media}});
      window.invoke=m=>new Promise(resolve=>listener({target:'video',id:'s',...m},{id:'test'},resolve));
    }""")
    page.add_script_tag(path=str(Path(__file__).parent/'extension/cadence.js'))
    page.add_script_tag(path=str(Path(__file__).parent/'extension/video.js'))
    result=page.evaluate("invoke({op:'start',fps:10,until:Date.now()+8000})")
    print(result)
    assert result.get('sequence')==1
    page.wait_for_timeout(700)
    frame=page.evaluate("invoke({op:'pull'})")
    assert frame['sequence']>1 and frame['raw'].startswith('iVBOR')
    assert 0<frame['source_presented_at']<=frame['capture_started_at']<=frame['time'],frame
    page.evaluate("invoke({op:'stop'})")
    assert page.evaluate("media.getTracks()[0].readyState")=='ended'
    assert 'error' in page.evaluate("invoke({op:'pull'})")
    print('PASS video frame, latest, stop',frame['sequence'])
    browser.close()
