import {materials,textures,particles,sabers,saberVideos,palettes} from './studio-catalog.mjs';
import {DEFAULTS,PRESETS,presetOptions} from './effect-presets.mjs';
import {createCue} from './effect-timeline.mjs';
import {createEffectPreview} from './effect-preview.mjs';
const studioSelects={surface:textures,particleProfile:particles,saberStyle:sabers,saberMode:['realtime','video'],saberVideo:saberVideos,theme:['custom',...Object.keys(palettes)]};
const selectOptions=values=>values.map(v=>`<option value="${v}">${v}</option>`).join('');
const selectControl=(key,label)=>`<label class="effect-select">${label}<select id="${key}">${selectOptions(studioSelects[key])}</select></label>`;
const PARAMETERS = {
  outlineMix:'studio-outline',textureMix:'studio-texture',textureSpeed:'studio-scroll',rays:'studio-rays',streaklets:'studio-streaklets',smokeOpacity:'studio-smoke',
  bloomGain:"bloom-gain",bloomRadius:"bloom-radius",bloomThreshold:"bloom-threshold",smokeTurbulence:"smoke-turbulence",smokeDensity:"smoke-density",smokeRise:"smoke-rise",backgroundGain:"background-gain",reflectionGain:"reflection-gain",reflectionRange:"reflection-range",
  particleSize:'particle-size', particleGain:'particle-gain', lineGain:'line-gain', flameHeight:'flame-height', flameSpeed:'flame-speed',
  barWidth:'note-width', fallSeconds:'note-fall', coreGain:'note-core', tailFade:'note-tail',
  curveGain:'curve-gain', curveWidth:'curve-width', trailLength:'trail-length', trailLife:'trail-life',
  swayAmount:'sway-amount', waveHeight:'wave-height',
};
const LAYERS = [
  ['แสงภาพยนตร์', [['bloom','แสงฟุ้งหลายระยะ',true],['dissolve','โน้ตสลายเป็นเศษแสง',true],['curlSmoke','ควันสีไหลวน'],['cascade','น้ำพุประกายหลายชั้น'],['reflections','แสงส่องมือและคีย์',true]]],
  ['ฉากหลัง', [['waterLight','แสงสะท้อนผิวน้ำ'],['smoothCamera','กล้องเคลื่อนตามเพลง'],['nebula','เนบิวลา'],['stars','ฝุ่นดาว'],['ambientRings','วงแสงตอบสนองเพลง']]],
  ['เส้นโค้งและคลื่น', [
    ['ribbons', 'สายแสงไหล'], ['arcs', 'โค้งเชื่อมคอร์ด'],
    ['lotus', 'กลีบบัวแสง'], ['strings', 'สายสั่น'], ['ripples', 'คลื่นกระแทก'], ['spectrum', 'คลื่นตอบสนองโน้ต'],
    ['comets', 'ดาวหาง'], ['aurora', 'ม่านแสงออโรรา'],
  ]],
  ['อนุภาค', [
    ['sparks', 'สะเก็ดไฟ', true], ['fireworks', 'พลุ'], ['fireflies', 'หิ่งห้อย'],
    ['mist', 'หมอก'], ['fountain', 'ละอองต่อเนื่องตอนค้างคีย์'],
  ]],
  ['แสงที่คีย์', [
    ['flare', 'เส้นแสงกระทบคีย์', true], ['electric', 'คลื่นไฟ'],
    ['flame', 'เปลวแสง'], ['pillars', 'เสาแสงเมื่อ velocity > 100'],
    ['hold', 'แสงขอบคีย์ตอนกดค้าง', true], ['pedal', 'แสงขอบจอเมื่อเหยียบแป้น Sustain'],
  ]],
];
const PALETTES = {
  ocean:['#369dff','#ffb340'], mint:['#4cda9b','#448cff'], dusk:['#d35cff','#ff825b'],
  ice:['#78cfff','#b6acff'], rose:['#fa74b5','#ffc99b'], jade:['#53dfc2','#d6f3b3'],
};
const barLayers = [['labels','ชื่อโน้ต'],['neon','แกนแสงนีออน',true], ['tail','ไล่จางหางโน้ต',true], ['velocity','ความสว่างตามแรงกด',true]];
const checkbox = ([id, text, checked]) => `<label><input id="fx-${id}" type="checkbox"${checked ? ' checked' : ''}> ${text}</label>`;
const slider = (id, name, min, max, step, value) =>
  `<label class="effect-slider"><span>${name} <output for="${id}"></output></span>
    <input id="${id}" type="range" min="${min}" max="${max}" step="${step}" value="${value}"></label>`;

export function createNoteEffectControls(container, changed) {
  let cues=[];
  container.innerHTML = `
    <section class="effect-group effect-presets" aria-label="ชุดเอฟเฟคสำเร็จรูป">
      <h2>ชุดแสงสำเร็จรูป</h2>
      <div class="preset-grid">${Object.entries(PRESETS).map(([id,preset]) => `<button type="button" data-preset="${id}" aria-pressed="false">${preset.name}</button>`).join('')}</div>
      <div id="fx-preview" aria-label="ตัวอย่างเอฟเฟคเคลื่อนไหว"></div>
      <small id="fx-summary" aria-live="polite"></small>
    </section>
    <section class="effect-group" aria-label="ตกแต่งแท่งโน้ต">
      <h2>แท่งโน้ต</h2>
      <label class="effect-select">รูปแบบ<select id="note-style">
        <option value="glow">เรืองแสง</option><option value="flat">สีเรียบ</option><option value="sketch">ลายเส้น</option>
        <option value="glass">แก้ว</option><option value="gradient">ไล่เฉด</option><option value="outline">ขอบแสง</option>
        ${selectOptions(materials.filter(v=>!['sketch','glass','outline'].includes(v)))}
      </select></label>
      ${selectControl('surface','พื้นผิวแท่งโน้ต')}
      ${selectControl('theme','โทนสีตามระดับเสียงและแรงกด')}
      ${slider('studio-outline','น้ำหนักขอบ',0,1,.01,.4)}
      ${slider('studio-texture','ความเข้มพื้นผิว',0,1,.01,.6)}
      ${slider('studio-scroll','ความเร็วพื้นผิว',-2,2,.02,.22)}
      <div class="effect-toggles">${barLayers.map(checkbox).join('')}</div>
      ${slider('note-corner','มุมโค้ง (มม.)',0,9,.5,3)}
      ${slider('note-width','ความกว้างแท่ง',.45,1,.05,.8)}
      ${slider('note-fall','เวลามองเห็นล่วงหน้า (วินาที)',1,5,.1,2.6)}
      ${slider('note-core','ความสว่างแกน',0,1,.05,.35)}
      ${slider('note-tail','ความจางปลายหาง',0,1,.05,.55)}
    </section>
    <section class="effect-group"><h2>ประกายและเส้นกระทบคีย์</h2>
      ${selectControl('particleProfile','รูปแบบอนุภาค')}
      ${selectControl('saberMode','การสร้างเส้นแสง')}
      ${selectControl('saberStyle','เส้นแสงเรียลไทม์')}
      ${selectControl('saberVideo','คลิปเส้นแสง')}
      ${slider('studio-rays','ลำแสง',0,2,.02,0)}
      ${slider('studio-streaklets','เส้นประกาย',0,2,.02,0)}
      ${slider('studio-smoke','ความทึบไฟและควัน',0,2,.02,1)}
    </section>
    ${LAYERS.map(([title, layers]) => `<section class="effect-group" aria-label="${title}">
      <h2>${title}</h2><div class="effect-toggles">${layers.map(checkbox).join('')}</div>
    </section>`).join('')}
    <section class="effect-group" aria-label="ปรับรูปทรงเส้นและคลื่น">
      <h2>ปรับเส้นและคลื่น</h2>
      <label>รูปทรงสายแสง<select id="ribbon-style"><option value="silk">เส้นไหม</option><option value="braid">เกลียวคู่</option><option value="stream">เส้นฝอย</option></select></label>
      <label>รูปทรงคลื่น<select id="wave-style"><option value="silk">เนินนุ่ม</option><option value="pulse">ระลอก</option><option value="echo">คลื่นซ้อน</option></select></label>
      ${slider('curve-gain','ความเข้มเส้น',0,1.5,.05,.65)}
      ${slider('curve-width','ความหนาเส้น',.35,2,.05,1)}
      ${slider('trail-length','ระยะสายแสง',.2,.8,.02,.58)}
      ${slider('trail-life','เวลาไหลขึ้น (วินาที)',.8,5,.1,2.4)}
      ${slider('sway-amount','ความกว้างการพลิ้ว',0,3,.1,1)}
      ${slider('wave-height','ความสูงคลื่น',.2,3,.1,1)}
    </section>
    <section class="effect-group" aria-label="รายละเอียดแสงภาพยนตร์">
      <h2>รายละเอียดแสงภาพยนตร์</h2>
      <label>เศษโน้ต<select id="debris-style"><option value="crystal">คริสตัล</option><option value="dust">ฝุ่นประกาย</option><option value="ash">เถ้า</option></select></label>
      ${slider('bloom-gain','ความเข้มแสงฟุ้ง',0,1.5,.05,.45)}
      ${slider('bloom-radius','รัศมีแสงฟุ้ง',.5,4,.1,1.5)}
      ${slider('bloom-threshold','จุดเริ่มเรืองแสง',.3,2,.05,1.1)}
      ${slider('smoke-turbulence','ความปั่นป่วนควัน',0,2,.1,1)}
      ${slider('smoke-density','ความหนาควัน',0,2,.1,1)}
      ${slider('smoke-rise','ความเร็วควัน',.5,2,.1,1)}
      ${slider('background-gain','ความสว่างฉากหลัง',0,1,.05,.35)}
      ${slider('reflection-gain','ความเข้มแสงบนมือ',0,3,.1,1)}
      ${slider('reflection-range','ระยะส่องแสง (เมตร)',.1,.5,.01,.25)}
    </section>
    <section class="effect-group" aria-label="ไทม์ไลน์เอฟเฟค">
      <h2>ไทม์ไลน์เอฟเฟค</h2>
      <label><input id="fx-timeline" type="checkbox"> เปลี่ยนชุดแสงตามช่วงเพลง</label>
      <small>เวลาเป็นวินาที · ช่วงต้องไม่ทับกัน · หรี่แสงขณะเปลี่ยนชุด</small>
      <label>เริ่ม <input id="cue-start" type="number" min="0" step=".1" value="0"></label>
      <label>จบ <input id="cue-end" type="number" min="0" step=".1" value="30"></label>
      <label>ชุดแสง<select id="cue-preset">${Object.entries(PRESETS).map(([id,p])=>`<option value="${id}">${p.name}</option>`).join('')}</select></label>
      <button id="cue-add" type="button">เพิ่มช่วง</button><span id="cue-error" role="alert"></span><div id="cue-list"></div>
    </section>
    <section class="effect-group effect-parameters" aria-label="สีและความเข้ม">
      <h2>สีและความเข้ม</h2>
      <label class="effect-select">การลงสี <select id="light-color">
        <option value="hands">แยกตามมือ</option><option value="fingers">แยกตามนิ้ว</option>
      </select></label>
      <label class="effect-select">ชุดสี <select id="fx-palette">
        <option value="ocean">น้ำเงิน–ทอง</option><option value="mint">เขียว–ฟ้า</option>
        <option value="dusk">ม่วง–ส้ม</option><option value="ice">ไอซ์</option><option value="rose">โรสโกลด์</option><option value="jade">หยก</option><option value="custom">กำหนดเอง</option>
      </select></label>
      <div class="hand-colors">
        <label>ซ้าย <input id="left-light" type="color" value="${PALETTES.ocean[0]}"></label>
        <label>ขวา <input id="right-light" type="color" value="${PALETTES.ocean[1]}"></label>
      </div>
      ${slider('light-intensity','ความเข้มแสง',0,1.5,.05,1)}
      ${slider('particle-count','จำนวนอนุภาค',0,2,.1,1)}
      ${slider('ribbon-sway','ความเร็วริบบอน',0,3,.1,1)}
      ${slider('particle-size','ขนาดอนุภาค',.3,2,.1,1)}
      ${slider('particle-gain','ความสว่างอนุภาค',0,2,.1,1)}
      ${slider('line-gain','ความสว่างเส้นกระทบคีย์',0,1.5,.05,.65)}
      ${slider('flame-height','ความสูงเปลวไฟ',.3,1.5,.1,1)}
      ${slider('flame-speed','ความเร็วเปลวไฟ',.2,2,.1,1)}
    </section>`;
  const field = id => container.querySelector('#' + id);
  const layerIds = [...barLayers, ...LAYERS.flatMap(([, layers]) => layers)].map(([id]) => id);
  const ranges = [...container.querySelectorAll('input[type=range]')];
  const palette = field('fx-palette'), left = field('left-light'), right = field('right-light');

  function read() {
    const options = {
      ...Object.fromEntries(Object.keys(studioSelects).map(k=>[k,field(k).value])),
      noteStyle:field('note-style').value, colorMode:field('light-color').value,
      left:left.value, right:right.value, corner:+field('note-corner').value,
      ...Object.fromEntries(Object.entries(PARAMETERS).map(([key,id]) => [key,+field(id).value])),
      timelineEnabled:field("fx-timeline").checked,timeline:cues,debrisStyle:field("debris-style").value,
      ribbonStyle:field('ribbon-style').value, waveStyle:field('wave-style').value,
      intensity:+field('light-intensity').value, count:+field('particle-count').value, sway:+field('ribbon-sway').value,
    };
    for (const id of layerIds) options[id] = field('fx-' + id).checked;
    field('saberVideo').disabled=options.saberMode!=='video';
    field('saberStyle').disabled=options.saberMode==='video';
    for (const picker of [left, right, palette]) picker.disabled = options.colorMode !== 'hands';
    for (const range of ranges) range.parentElement.querySelector('output').value = range.value;
    field('fx-summary').textContent = `${layerIds.filter(id => !barLayers.some(([bar]) => bar === id) && options[id]).length} ชั้นแสงเปิดอยู่ · เปิดซ้อนได้ทุกแบบ`;
    return options;
  }

  function renderCues(){
    field('cue-list').replaceChildren();
    cues.forEach((cue,index)=>{const row=document.createElement('div');row.textContent=`${cue.start}–${cue.end}s · ${PRESETS[cue.preset].name} `;
      const remove=document.createElement('button');remove.type='button';remove.textContent='ลบ';remove.onclick=()=>{cues=cues.filter((_,i)=>i!==index);renderCues();options=read();changed();};row.append(remove);field('cue-list').append(row);});
  }
  field('cue-add').onclick=()=>{try{const cue=createCue(field('cue-start').value,field('cue-end').value,field('cue-preset').value,cues);cues=[...cues,cue].sort((a,b)=>a.start-b.start);field('cue-error').textContent='';renderCues();options=read();changed();}catch(error){field('cue-error').textContent=error.message;}};
  let options = read();
  createEffectPreview(field('fx-preview'),()=>options);
  let previousSet;
  function set(next) {
    if (next === previousSet) return;
    previousSet = next;
    for (const el of container.querySelectorAll("[data-preset]")) el.setAttribute("aria-pressed","false");
    const merged = {...options, ...next};
    for(const key of Object.keys(studioSelects))field(key).value=merged[key]??studioSelects[key][0];
    if(next.timeline) {cues=next.timeline.filter(cue=>Object.hasOwn(PRESETS,cue.preset));renderCues();}
    if(next.timelineEnabled!==undefined)field("fx-timeline").checked=next.timelineEnabled;
    for (const id of layerIds) field('fx-' + id).checked = !!merged[id];
    for (const [key,id] of Object.entries({...PARAMETERS, noteStyle:'note-style', colorMode:'light-color', left:'left-light', right:'right-light', corner:'note-corner', intensity:'light-intensity', count:'particle-count', sway:'ribbon-sway', ribbonStyle:'ribbon-style', waveStyle:'wave-style',debrisStyle:'debris-style'})) {
      if (merged[key] !== undefined) field(id).value = merged[key];
    }
    if (!field('note-style').value) field('note-style').value = 'flat';
    palette.value=Object.entries(PALETTES).find(([,colors])=>colors[0].toLowerCase()===left.value&&colors[1].toLowerCase()===right.value)?.[0]??'custom';
    options = read();
  }
  container.addEventListener('click', event => {
    const button = event.target.closest('[data-preset]');
    if (!button) return;
    set(presetOptions(button.dataset.preset));
    for (const el of container.querySelectorAll('[data-preset]')) el.setAttribute('aria-pressed', String(el === button));
    palette.value = 'custom';
    changed();
  });
  container.addEventListener('input', event => {
    previousSet = undefined;
    if ([palette,left,right].includes(event.target))field('theme').value='custom';
    if (event.target === palette && PALETTES[palette.value]) [left.value, right.value] = PALETTES[palette.value];
    if (event.target === left || event.target === right) palette.value = 'custom';
    options = read();
    for (const el of container.querySelectorAll('[data-preset]')) el.setAttribute('aria-pressed','false');
    changed();
  });
  set(presetOptions("cinema"));
  container.querySelector("[data-preset=cinema]").setAttribute("aria-pressed","true");
  return {get:() => options, set};
}
