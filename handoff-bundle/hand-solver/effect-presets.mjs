import {studioDefaults} from './studio-catalog.mjs';
export const DEFAULTS = {...studioDefaults,
  wingsGain:1.15,wingsLift:1,wingsSpeed:2.4,wingsSize:1,orbitGain:1.15,orbitSize:1,orbitSpeed:.85,
  brushLife:1.65,brushGain:1.15,brushHeight:1,lotusPetals:5,velocityDepth:.6,holdGain:1,flashLife:.32,pedalGain:1,
  bloom:true,bloomGain:.38,bloomRadius:1.5,bloomThreshold:.85,smokeTurbulence:1,smokeDensity:1,smokeRise:1,backgroundGain:.35,reflectionGain:1,reflectionRange:.25,debrisStyle:"crystal",reflections:true,particleSize:1.45,particleGain:1,lineGain:.65,lineSpread:1.35,flameHeight:1,flameSpeed:1,noteStyle:'glow', colorMode:'hands', left:'#369dff', right:'#ffb340', corner:3,
  customStops:[{color:'#4caeff',pos:0},{color:'#b86bff',pos:0.5},{color:'#ffc681',pos:1}], gradientMode:'pitch', colorHue:0, colorSat:1,
  intensity:.8, count:.7, sway:1, neon:true, tail:true, velocity:true, flare:true, hold:true,
  barWidth:.8, fallSeconds:2.6, coreGain:.55, tailFade:.55, curveGain:.65, curveWidth:1.35,
  trailLength:.58, trailLife:2.4, swayAmount:1, waveHeight:1, ribbonStyle:'silk', waveStyle:'silk',
  sparkSpread:1, sparkCount:1, sparkSize:1, sparkLift:1, moteSpread:1, moteCount:1, moteSize:1, mistSpread:1,
  beamGain:1, beamFollow:.6, beamHaze:1, filmGrain:1, filmVignette:1, filmLeak:1, filmHalation:1, filmBars:0};
export const PRESETS = {
  recital:{name:'Practice · คีย์ล้วน',options:{noteStyle:'flat',left:'#8ddaff',right:'#ffbe76',corner:3.5,barWidth:.88,
    neon:false,tail:false,bloom:false,flare:false,hold:false,pedal:false,reflections:false,velocity:false,highlightKeys:true}},
  butterfly:{name:'Butterfly Garden',options:{wings:true,wingsSize:1.1,wingsGain:1.4,stars:true,starsGain:.48,noteStyle:'glass',left:'#60e6d6',right:'#ff94bf',bloom:false,curveGain:1.05,tail:false,coreGain:.43}},
  eclipse:{name:'Twin Orbits',options:{orbit:true,orbitSize:1.16,orbitGain:1.3,noteStyle:'outline',left:'#969aff',right:'#ffbb72',curveGain:1.1,tail:false,bloom:false,coreGain:.42}},
  ink:{name:'Silk & Ink',options:{brush:true,brushLife:1.9,noteStyle:'gradient',left:'#81bfff',right:'#efad8e',neon:false,coreGain:.38,bloom:false,tail:false,curveGain:1.25,flare:false}},
  cathedral:{name:'Crystal Hall',options:{noteStyle:'gems',surface:'Glass Bumpy',theme:'amethyst gold',saberStyle:'mist',particleProfile:'twirl',waterLight:true,textureMix:.65,coreGain:.72}},
  nocturne:{name:'Midnight Jazz',options:{noteStyle:'bronze',surface:'Metal Rough',theme:'jazz club',saberStyle:'straight',particleProfile:'patrik',smoothCamera:true,textureMix:.55,coreGain:.68}},
  arcade:{name:'Arcade Current',options:{noteStyle:'flux',surface:'Light Trails',theme:'retro arcade',saberStyle:'electric',particleProfile:'long streaklets',streaklets:.65,coreGain:.65,bloomGain:.34}},

  cinema:{name:'Cinematic',options:{bloom:true,dissolve:true,curlSmoke:true,stars:true,reflections:true,noteStyle:'glass',left:'#4caeff',right:'#ffc681',coreGain:.62}},
  galaxy:{name:'Galaxy',options:{bloom:true,nebula:true,stars:true,aurora:true,ambientRings:true,cascade:true,noteStyle:'gradient',left:'#5edcd5',right:'#d099ff',coreGain:.6}},
  clean:{name:'Studio',options:{noteStyle:'glass',coreGain:.48,intensity:.65,bloomGain:.3}},
  silk:{name:'Silk',options:{ribbons:true,fireflies:true,curveGain:1,curveWidth:1.2,left:'#78cfff',right:'#b6acff',coreGain:.5}},
  prism:{name:'Prism',options:{noteStyle:'gradient',ribbons:true,ribbonStyle:'braid',curveGain:1.1,curveWidth:1.2,sparks:true,left:'#d35cff',right:'#ff825b',coreGain:.65}},
  wave:{name:'Resonance',options:{spectrum:true,spectrumGain:1.3,ripplesGain:1.2,curveGain:1.1,waveStyle:'echo',ripples:true,noteStyle:'outline',left:'#53dfc2',right:'#a2dfff'}},
  aurora:{name:'Aurora',options:{aurora:true,mist:true,fireflies:true,noteStyle:'glass',left:'#53dfc2',right:'#b6acff',curveGain:.9}},
  ember:{name:'Ember',options:{flame:true,sparks:true,fountain:true,noteStyle:'gradient',left:'#ff7952',right:'#ffd088',coreGain:.65}},
  horizon:{name:'Event Horizon',options:{blackhole:true,nebula:true,bloom:true,dissolve:true,debrisStyle:'dust',noteStyle:'glass',left:'#90b5ef',right:'#eaceaa',particleGain:.85,backgroundGain:.10,bloomGain:.24,coreGain:.55}},
  lotus:{name:'Moon Lotus',options:{lotus:true,lotusGain:1.35,curveGain:1.3,noteStyle:'glass',left:'#79dacc',right:'#f4a3cc',coreGain:.55}},
  strings:{name:'String Resonance',options:{strings:true,stringsGain:1.35,curveGain:1.25,noteStyle:'outline',left:'#80bfff',right:'#ffc680'}},
  starlight:{name:'Starlight',options:{constellation:true,constellationReach:1.6,constellationGain:1.25,shockwave:true,stars:true,starsGain:1.35,bloom:true,bloomGain:.30,noteStyle:'glass',left:'#8fc8ff',right:'#ffd99a',curveGain:.9}},
  concert:{name:'Concert Hall',options:{stageLights:true,film:true,bloom:true,bloomGain:.32,noteStyle:'glass',left:'#7fb8ff',right:'#ffc27a',beamFollow:.75,filmLeak:.75,coreGain:.55}},
  cosmic:{name:'Cosmic',options:{comets:true,fireworks:true,ripples:true,noteStyle:'outline',left:'#aa85ff',right:'#f69ada'}},
};

export const EFFECT_KEYS=['wings','orbit','brush','neon','tail','velocity','ribbons','arcs','ripples','lotus','strings','spectrum','comets','aurora','sparks','fireworks','fireflies','mist','fountain','flare','electric','flame','pillars','hold','pedal','bloom','dissolve','curlSmoke','cascade','nebula','stars','ambientRings','reflections','blackhole','shockwave','constellation','stageLights','film'];
export function presetOptions(id){return {...Object.fromEntries(EFFECT_KEYS.map(key=>[key,false])),...DEFAULTS,customStops:DEFAULTS.customStops.map(s=>({...s})),highlightKeys:true,...PRESETS[id]?.options};}
