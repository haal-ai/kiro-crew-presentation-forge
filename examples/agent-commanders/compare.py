"""Pair actual before/after browser screenshots; no invented product screens."""
from pathlib import Path
import argparse
import io
from PIL import Image, ImageDraw, ImageFont, ImageOps
from playwright.sync_api import sync_playwright
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('before',type=Path);p.add_argument('review',type=Path);p.add_argument('output',type=Path)
a=p.parse_args();selected=[1,5,10];frames={}
with sync_playwright() as pw:
 b=pw.chromium.launch(channel='chrome',headless=True)
 page=b.new_page(viewport={'width':1280,'height':720});page.context.set_offline(True)
 page.goto(a.before.resolve().as_uri(),wait_until='load')
 for n in range(1,11):
  page.wait_for_timeout(600)
  if n in selected:
   if n==5:page.locator('.slide.active .mermaid svg').wait_for()
   frames[n]=Image.open(io.BytesIO(page.screenshot())).convert('RGB')
  if n<10:page.keyboard.press('ArrowRight')
 b.close()
canvas=Image.new('RGB',(1280,1140),'#e1e7f1');draw=ImageDraw.Draw(canvas)
font_path=Path('/System/Library/Fonts/Supplemental/Arial.ttf')
font=ImageFont.truetype(str(font_path),24) if font_path.exists() else ImageFont.load_default()
draw.text((16,12),'BEFORE',fill='#061248',font=font);draw.text((656,12),'AFTER',fill='#061248',font=font)
for i,n in enumerate(selected):
 for col,img in [(0,frames[n]),(1,Image.open(a.review/f'slide-{n:02d}.png').convert('RGB'))]:
  canvas.paste(ImageOps.contain(img,(632,355)),(col*640,48+i*364))
a.output.parent.mkdir(parents=True,exist_ok=True);canvas.save(a.output)
print(a.output)
