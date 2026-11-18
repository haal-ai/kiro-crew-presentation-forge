/* Presenter-controlled explanation, not an automatic slideshow. No dependencies. */
(() => {
  if (window.__pfScenesInstalled) return;
  window.__pfScenesInstalled = true;
  const state = new WeakMap();
  function setup() {
    document.querySelectorAll('.pf-scene').forEach(scene => {
      const beats = JSON.parse(scene.dataset.beats || '[]');
      const model = {beats, index:0, overview:false};
      state.set(scene, model);
      scene.addEventListener('click', e => {
        e.stopPropagation();
        const button = e.target.closest('[data-scene-action]');
        if (!button) return;
        if (button.dataset.sceneAction === 'overview') model.overview = !model.overview;
        else {
          model.overview = false;
          model.index = Math.max(0, Math.min(beats.length-1, model.index + (button.dataset.sceneAction === 'next' ? 1 : -1)));
        }
        draw(scene);
      });
      draw(scene);
    });
    // Animate only explicitly matched semantic objects across adjacent scenes.
    // Labels and ordinary element IDs are never treated as a match.
    let previous = document.querySelector('.slide.active');
    const deck = document.getElementById('deck');
    if (deck) new MutationObserver(() => {
      const next = document.querySelector('.slide.active');
      if (!next || next === previous) return;
      const old = previous;
      previous = next;
      if (!old || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
      const slides = [...deck.querySelectorAll('.slide')];
      if (Math.abs(slides.indexOf(next)-slides.indexOf(old)) !== 1) return;
      next.querySelectorAll('[data-continuity]').forEach(object => {
        const match = [...old.querySelectorAll('[data-continuity]')].find(x=>x.dataset.continuity===object.dataset.continuity);
        if (!match) return;
        const a=match.getBoundingClientRect(), b=object.getBoundingClientRect();
        const matrix=object.ownerSVGElement.getScreenCTM();
        if (!a.width || !b.width || !matrix || !object.animate) return;
        object.animate([
          {transform:`translate(${(a.x-b.x)/matrix.a}px,${(a.y-b.y)/matrix.d}px) scale(${a.width/b.width},${a.height/b.height})`,transformOrigin:'0 0',transformBox:'fill-box'},
          {transform:'none',transformOrigin:'0 0',transformBox:'fill-box'}
        ], {duration:600,easing:'cubic-bezier(.2,.7,.2,1)'});
      });
    }).observe(deck,{subtree:true,attributes:true,attributeFilter:['class']});
  }
  function draw(scene) {
    const model = state.get(scene);
    if (!model || !model.beats.length) return;
    const beat = model.beats[model.index];
    const focus = model.overview ? [] : (beat.focus || []);
    scene.querySelectorAll('[data-object]').forEach(object => {
      const selected = focus.includes(object.dataset.object);
      object.classList.toggle('is-muted', focus.length > 0 && !selected);
      object.classList.toggle('is-focused', selected);
    });
    scene.querySelector('.scene-step').textContent = model.overview ? 'Complete diagram' : `${model.index+1}/${model.beats.length} | ${beat.label}`;
    scene.querySelector('[data-scene-action="previous"]').disabled = model.index === 0;
    scene.querySelector('[data-scene-action="next"]').disabled = model.index === model.beats.length-1;
    scene.querySelector('[data-scene-action="overview"]').textContent = model.overview ? 'Return to step' : 'Overview';
    scene.dataset.step = String(model.index);
  }
  document.addEventListener('keydown', event => {
    if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey || event.target.closest('input,textarea,select,[contenteditable="true"]')) return;
    if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return;
    const scene = document.querySelector('.slide.active .pf-scene');
    const model = scene && state.get(scene);
    if (!model || !model.beats.length) return;
    const next = model.index + (event.key === 'ArrowRight' ? 1 : -1);
    if (next < 0 || next >= model.beats.length) return; // Deck navigation at either end.
    event.preventDefault();
    event.stopImmediatePropagation();
    model.overview = false;
    model.index = next;
    draw(scene);
  }, true);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', setup, {once:true});
  else setup();
})();
