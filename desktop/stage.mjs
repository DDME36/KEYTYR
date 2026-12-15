// Copies what the KEYTYR player needs into desktop/build (the folder @electron/packager turns into the app).
// The list comes from a crawl of the studio app through every hand, key look, preset, mood, camera, song and live mode
// (2026-11-26, 179 files, none missing); whole folders are taken where any file may be needed (all piano samples).
//   node desktop/stage.mjs [--all-songs | --no-songs]    then   npm run package
// By default reads desktop/songs-manifest.json (array of fixture stems) so copyrighted or duplicate takes are never
// shipped by accident. Pass --all-songs (or KEYTYR_STAGE_SONGS=all) for a personal build, or --no-songs for an empty library.
import { cpSync, mkdirSync, readdirSync, rmSync, statSync, writeFileSync, readFileSync, existsSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';
import { execFileSync } from 'node:child_process';

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = join(HERE, '..');
const BUILD = join(HERE, 'build');
const WWW = join(BUILD, 'www');
const HB = 'handoff-bundle';
const SOLVER = `${HB}/hand-solver`;
const V8 = `${HB}/hand-workshop/blender-v8`;

const SONGS_DIR = `${SOLVER}/runs-generator/out-hthesia`;
const MANIFEST = join(HERE, 'songs-manifest.json');
const stageMode = process.argv.includes('--all-songs') || process.env.KEYTYR_STAGE_SONGS === 'all' ? 'all'
  : (process.argv.includes('--no-songs') || process.env.KEYTYR_STAGE_SONGS === 'none' ? 'none' : 'manifest');

function pickSongFiles() {
  if (stageMode === 'none') return [];
  const all = readdirSync(join(REPO, SONGS_DIR)).filter(f => /^studio-.*-own-weighted\.(motion|meta)\.json$/.test(f));
  if (stageMode === 'all') {
    console.warn('warning: staging ALL studio-*-own-weighted takes (personal use only; check song copyrights before sharing).');
    return all.map(f => `${SONGS_DIR}/${f}`);
  }
  if (!existsSync(MANIFEST)) {
    console.error('error: missing desktop/songs-manifest.json (list of fixture stems to bundle).');
    console.error('  - Create desktop/songs-manifest.json (see desktop/songs-manifest.example.json) for a release build,');
    console.error('  - or run with --all-songs / KEYTYR_STAGE_SONGS=all for a personal build, or --no-songs for none.');
    process.exit(1);
  }
  const stems = JSON.parse(readFileSync(MANIFEST, 'utf8'));
  if (!Array.isArray(stems)) throw Error('desktop/songs-manifest.json must be a JSON array of fixture stems');
  const out = [];
  for (const stem of stems) {
    const motion = `${SONGS_DIR}/${stem}.motion.json`;
    if (!existsSync(join(REPO, motion))) throw Error(`manifest song missing: ${motion}`);
    out.push(motion);
    const meta = `${SONGS_DIR}/${stem}.meta.json`;
    if (existsSync(join(REPO, meta))) out.push(meta);
  }
  return out;
}

const files = [
  `${SOLVER}/studio-app.html`,
  ...readdirSync(join(REPO, SOLVER)).filter(f => f.endsWith('.mjs') && !/test/.test(f)).map(f => `${SOLVER}/${f}`),
  ...readdirSync(join(REPO, SOLVER, 'styles')).filter(f => f.endsWith('.css')).map(f => `${SOLVER}/styles/${f}`),
  `${SOLVER}/out/chord-shapes.motion.json`,
  ...pickSongFiles(),
  `${HB}/hand-workshop/correctives.mjs`, `${HB}/hand-workshop/keyboard-layout-v2.json`,
  ...['natural2', 'natural4', 'natural5', 'natural6', 'v8'].flatMap(h => [`${V8}/hands-${h}.glb`, `${V8}/hands-${h}.rig.json`]),
  ...['l', 'r'].flatMap(s => [`${V8}/natural2-${s}-flex.png`, `${V8}/natural4-${s}-flex.png`, `${V8}/skin-${s}-wrinkle-normal.png`,
    ...[0, 1, 2, 3, 4].flatMap(i => [`${V8}/natural4-${s}-mask-${i}.png`, `${V8}/skin-${s}-joint-mask-${i}.png`])]),
  `${HB}/piano-audio/engine.mjs`, `${HB}/piano-audio/room.mjs`, `${HB}/piano-audio/bank.json`, `${HB}/piano-audio/salamander`,
  `${HB}/character-viewer/vendor/three.module.js`, `${HB}/character-viewer/vendor/loaders/GLTFLoader.js`,
  `${HB}/character-viewer/vendor/utils/BufferGeometryUtils.js`, `${HB}/character-viewer/vendor/LICENSE-three.txt`,
  `${HB}/fonts`, `${HB}/brand/keytyr-upright-transparent-256.png`,
  `${HB}/brand/keytyr-app-icon-256.png`, `${HB}/brand/keytyr-welcome-art.webp`,   // favicon, welcome background (2026-11-26)
];

rmSync(BUILD, { recursive: true, force: true });
let bytes = 0, count = 0;
for (const rel of files) {
  const src = join(REPO, rel);
  if (!existsSync(src)) throw Error(`missing: ${rel}`);
  cpSync(src, join(WWW, rel), { recursive: true });
  const walk = p => statSync(p).isDirectory() ? readdirSync(p).forEach(f => walk(join(p, f))) : (bytes += statSync(p).size, count++);
  walk(src);
}
// Store morph correctives as sparse accessors on shipped copies only (already-packed GLBs are left alone).
const packPython = [join(REPO, '.venv-audio/Scripts/python.exe'), join(REPO, '.venv-gpu/Scripts/python.exe')].find(existsSync) || 'python';
execFileSync(packPython, [
  join(REPO, 'tasks/pack-hand-glb.py'),
  ...['hands-v8.glb', 'hands-natural5.glb', 'hands-natural6.glb'].map(f => join(WWW, V8, f)),
], { stdio: 'inherit' });

for (const f of ['main.js', 'selftest.js']) cpSync(join(HERE, f), join(BUILD, f));
cpSync(join(REPO, HB, 'launcher/keytyr.ico'), join(BUILD, 'keytyr.ico'));
const pkg = JSON.parse(readFileSync(join(HERE, 'package.json'), 'utf8'));
writeFileSync(join(BUILD, 'package.json'), JSON.stringify({
  name: pkg.name, productName: pkg.productName, version: pkg.version, description: pkg.description, author: pkg.author, main: 'main.js',
}, null, 2));
writeFileSync(join(BUILD, 'CREDITS.txt'), [
  'KEYTYR - made by Zentyr',
  '',
  'Piano sound: Salamander Grand Piano v3 by Alexander Holm, CC BY 3.0 (https://creativecommons.org/licenses/by/3.0/).',
  '  Original samples, unmodified; no endorsement by the author. Licence: www/handoff-bundle/piano-audio/salamander/LICENSE',
  '3D graphics: three.js, MIT licence (www/handoff-bundle/character-viewer/vendor/LICENSE-three.txt)',
  'Fonts: Kanit and Sarabun by Cadson Demak, SIL Open Font License 1.1 (www/handoff-bundle/fonts/OFL-*.txt)',
  'Hand model: based on MakeHuman (CC0), reshaped and textured by Zentyr',
  'App shell: Electron (MIT licence, LICENSE in the app folder)',
  '',
].join('\r\n'));
console.log(`staged ${count} files, ${(bytes / 1e6).toFixed(1)} MB -> ${relative(REPO, BUILD)}`);
