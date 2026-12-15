const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');
const { File } = require('node:buffer');
const source = fs.readFileSync(path.join(__dirname, '../src/components/SamplePicker.tsx'), 'utf8');
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022 } }).outputText;
const walk = node => !node || typeof node !== 'object' ? [] : Array.isArray(node) ? node.flatMap(walk) : [node, ...walk(node.props?.children)];
const text = node => Array.isArray(node) ? node.map(text).join(' ') : node && typeof node === 'object' ? text(node.props?.children) : typeof node === 'string' || typeof node === 'number' ? String(node) : '';
function load(fetch) {
  let state = [], effects = [], selected = [], closed = 0;
  const dialog = { open: false, showModal() { this.open = true; }, close() { this.open = false; closed++; } };
  const jsx = (type, props, key) => ({ type, props: props || {}, key });
  const module = { exports: {} };
  vm.runInNewContext(compiled, { module, exports: module.exports, require: name => name === 'react' ? {
    useState: () => [state, value => { state = value; }], useRef: () => ({ current: dialog }), useEffect: fn => effects.push(fn),
  } : name === 'react/jsx-runtime' ? { jsx, jsxs: jsx } : (() => { throw new Error(name); })(), fetch, File, AbortController });
  const render = () => module.exports.SamplePicker({ onPick: sample => selected.push(sample), onClose() {} });
  const first = render();
  return { api: module.exports, first, render, effects, selected, closed: () => closed, dialog };
}
(async () => {
  let checks = 0;
  const requests = [];
  const picker = load(async url => { requests.push(url); return { ok: false }; });
  let cards = walk(picker.first).filter(n => n.type === 'button' && n.props.className === 'sample-card');
  assert.equal(cards.length, 3); assert.ok(text(cards[0]).includes('Twisted flower vase')); assert.ok(text(cards[0]).includes('58,080'));
  assert.ok(text(cards[0]).includes('8 CAD faces in STEP'));
  assert.ok(text(cards[1]).includes('4 CAD faces in STEP'));
  assert.ok(text(cards[2]).includes('563 CAD faces in STEP'));
  assert.ok(text(cards[1]).includes('Lotus petal')); assert.ok(text(cards[1]).includes('52,254')); assert.ok(text(cards[2]).includes('26,062'));
  const references = walk(picker.first).filter(n => n.type === 'a'); assert.equal(references.length, 3);
  assert.ok(references.some(n => n.props["aria-label"] === "Download STEP for Bolt" && n.props.href === "/assets/samples/Bolt-Test-Reference.step"));
  assert.ok(references.every(n => n.props.href.startsWith('/assets/samples/') && n.props.download.endsWith('.step')));
  const images = walk(picker.first).filter(n => n.type === 'img'); assert.equal(images.length, 3); assert.ok(images.every(n => n.props.src.startsWith('/assets/samples/')));
  cards.forEach(card => card.props.onClick());
  assert.deepEqual(picker.selected.map(x => x.file), ['Twisted-Flower-Vase.stl', 'Lotus-Petal.stl', 'Bolt_Test.stl']); assert.equal(picker.closed(), 3);
  checks++;
  picker.effects.forEach(effect => effect()); await new Promise(resolve => setImmediate(resolve));
  assert.equal(picker.dialog.open, true); assert.equal(walk(picker.render()).filter(n => n.props.className === 'sample-card').length, 3);
  checks++;
  const local = load(async url => ({ ok: true, json: async () => [
    { name: 'Local part', file: 'local part.obj', image: 'local.webp', kind: 'mesh', faceCount: 12, description: 'Local', local: true },
    { name: 'Duplicate bolt', file: 'Bolt_Test.stl', image: 'Bolt.webp', kind: 'bolt', faceCount: 26062, local: true },
  ] }));
  local.effects.forEach(effect => effect()); await new Promise(resolve => setImmediate(resolve));
  cards = walk(local.render()).filter(n => n.props.className === 'sample-card'); assert.equal(cards.length, 4); assert.ok(text(cards[0]).includes('Local part'));
  assert.ok(walk(cards[0]).find(n => n.type === 'img').props.src.startsWith('/assets/local-samples/'));
  checks++;
  let fetched;
  const reader = load(async url => { fetched = url; return { ok: true, blob: async () => new Blob(['mesh bytes']) }; });
  const file = await reader.api.readSampleMesh({ file: 'Lotus-Petal.stl', kind: 'mesh' });
  assert.equal(fetched, '/assets/samples/Lotus-Petal.stl'); assert.equal(file.name, 'Lotus-Petal.stl'); assert.equal(await file.text(), 'mesh bytes');
  await reader.api.readSampleMesh({ file: 'local part.obj', local: true }); assert.equal(fetched, '/assets/local-samples/local%20part.obj');
  checks++;
  const failed = load(async () => ({ ok: false }));
  await assert.rejects(() => failed.api.readSampleMesh({ file: 'missing.stl' }), /Could not load missing.stl from the bundled samples/);
  checks++;
  console.log(`${checks} sample catalog, dialog, local-loader and failure checks passed`);
})().catch(error => { console.error(error); process.exitCode = 1; });
