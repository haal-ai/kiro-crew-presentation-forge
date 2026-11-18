"""Offline browser checks plus a screenshot contact sheet for the example."""
from pathlib import Path
import argparse
import io
import json
from PIL import Image, ImageOps
from playwright.sync_api import sync_playwright

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('html',type=Path)
parser.add_argument('--output',type=Path,required=True)
args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
issues=[];errors=[];screens=[];interactions=[]
with sync_playwright() as pw:
 browser=pw.chromium.launch(channel='chrome',headless=True)
 context=browser.new_context(viewport={'width':1280,'height':720},offline=True,reduced_motion='reduce')
 page=context.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
 page.goto(args.html.resolve().as_uri(),wait_until='load')
 for index in range(12):
  page.wait_for_timeout(80)
  active=page.locator('.slide.active')
  assert active.get_attribute('id')==f'slide-{index+1}'
  fit=active.evaluate('''slide => [...slide.querySelectorAll('.scene-text')].filter(e => e.scrollHeight>e.clientHeight+2 || e.scrollWidth>e.clientWidth+2).map(e=>({text:e.textContent,scroll:[e.scrollWidth,e.scrollHeight],box:[e.clientWidth,e.clientHeight]}))''')
  if fit:issues.append({'slide':index+1,'clipped_text':fit})
  scene=active.locator('.pf-scene')
  controls=scene.locator('.scene-controls')
  if controls.count():
   assert scene.get_attribute('data-step')=='0'
   page.keyboard.press('ArrowRight')
   assert active.get_attribute('id')==f'slide-{index+1}'
   assert scene.get_attribute('data-step')=='1'
   scene.locator('[data-scene-action="overview"]').click()
   assert scene.locator('.is-muted').count()==0
   scene.locator('[data-scene-action="overview"]').click()
   scene.locator('[data-scene-action="previous"]').click()
   assert scene.get_attribute('data-step')=='0'
   interactions.append(index+1)
  screens.append(Image.open(io.BytesIO(page.screenshot())).convert('RGB'))
  page.screenshot(path=str(args.output/f'slide-{index+1:02d}.png'))
  if index<11:
   for _ in range(14):
    page.keyboard.press('ArrowRight')
    if page.locator('.slide.active').get_attribute('id')!=f'slide-{index+1}':break
   else:raise AssertionError('Explanation steps prevented deck navigation')
 page.keyboard.press('n')
 assert len(page.locator('#notes-text').inner_text())>100
 page.keyboard.press('n')
 page.set_viewport_size({'width':1024,'height':768})
 scene=page.locator('.slide.active .pf-scene')
 box=scene.bounding_box();assert box['width']==1024
 # The runtime must not consume diagram steps when a note field has focus.
 page.keyboard.press('a')
 field=page.locator('#anno-textarea');field.fill('Check source')
 field.press('ArrowLeft')
 assert page.locator('.slide.active').get_attribute('id')=='slide-12'
 page.keyboard.press('a')
 # Print exposes the complete explanation, even when a focus step was active.
 page.emulate_media(media='print')
 assert all(not x.is_visible() for x in page.locator('.scene-controls').all())
 # Explicit object continuity uses one bounded animation, and respects reduced motion.
 motion_context=browser.new_context(viewport={'width':1280,'height':720},offline=True)
 motion_page=motion_context.new_page()
 motion_page.goto(args.html.resolve().as_uri(),wait_until='load')
 motion_page.keyboard.press('ArrowRight')
 motion_page.keyboard.press('ArrowRight')
 motion_page.wait_for_function("document.querySelector('.slide.active [data-continuity]')?.getAnimations().some(a=>a.effect.getTiming().duration===600)")
 motion_page.wait_for_timeout(700)
 assert motion_page.locator('.slide.active [data-continuity]').evaluate('(e)=>e.getAnimations().length')==0
 motion_page.emulate_media(reduced_motion='reduce')
 motion_page.keyboard.press('ArrowLeft')
 motion_page.keyboard.press('ArrowRight')
 assert motion_page.locator('.slide.active [data-continuity]').evaluate('(e)=>e.getAnimations().length')==0
 browser.close()
contact=Image.new('RGB',(1280,4*240),(225,231,241))
for i,frame in enumerate(screens):
 frame=ImageOps.contain(frame,(416,234));contact.paste(frame,((i%3)*426,(i//3)*240))
contact.save(args.output/'contact-sheet.png')
report={'slides_checked':12,'offline':True,'reduced_motion':True,'interactive_slides':interactions,'clipped_text':issues,'page_errors':errors,'notes':True,'print_controls_hidden':True,'bounded_continuity':True,'continuity_respects_reduced_motion':True}
(args.output/'browser-checks.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report,indent=2))
if issues or errors:raise SystemExit(1)
