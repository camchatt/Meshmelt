/* Deterministic React control/payload checks; uses the existing TypeScript compiler. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { File } = require('node:buffer');
const ts = require('typescript');
const sourcePath = path.join(__dirname, '../src/components/MeshWorkbench.tsx');
const componentSource = fs.readFileSync(sourcePath, 'utf8');
const compiled = ts.transpileModule(componentSource, { compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022 } }).outputText;
const baseJob = { id: 'source-job', name: 'box.stl', status: 'ready', tolerance_mm: .01, created_at: 0, started_at: 0, source_preview_ready: true, source_info: { health: { triangles: 12 } }, repair: { status: 'ready', changed: false, before: { triangles: 12 }, after: { triangles: 12 } } };
const elements = node => {
  if (!node || typeof node !== 'object') return [];
  if (Array.isArray(node)) return node.flatMap(elements);
  return [node, ...elements(node.props?.children)];
};
const walkPhaseSteps = node => elements(node).filter(n => n.type === 'ol').length;
const text = node => Array.isArray(node) ? node.map(text).join(' ') : node && typeof node === 'object' ? text(node.props?.children) : typeof node === 'string' || typeof node === 'number' ? String(node) : '';
function harness(initialJob = baseJob) {
  const states = [], refs = [], calls = [];
  let cursor = 0, refCursor = 0, root;
  const api = {
    convert: async (...args) => { calls.push(['convert', ...args]); return { ...baseJob, id: 'conversion-job', status: 'running', policy: args[1], strategy: args[3], strategy_options: args[4], intent: args[2] }; },
    cancel: async id => { calls.push(['cancel', id]); return { ...baseJob, id, status: 'cancelled', operation: initialJob?.operation ?? (initialJob?.status === 'preparing' ? 'prepare' : 'convert') }; },
    sample: async () => { calls.push(['sample']); return { ...baseJob, id: 'sample-job', name: 'Bolt_Test.stl', intent: { thread_pitch_mm: 1.5, head_diameter_mm: 16, overall_length_mm: 34.8 } }; },
    upload: async file => { calls.push(['upload', file.name]); return { ...baseJob, name: file.name }; },
    download: (id, kind) => `/api/mesh/jobs/${id}/download/${kind}`,
  };
  const react = {
    useState: initial => { const i = cursor++; if (!(i in states)) states[i] = i === 2 ? initialJob : initial; return [states[i], value => { states[i] = typeof value === 'function' ? value(states[i]) : value; }]; },
    useRef: initial => { const i = refCursor++; return refs[i] ??= { current: initial }; },
    useEffect: () => {}, useCallback: fn => fn,
  };
  const jsx = (type, props, key) => ({ type, props: props || {}, key });
  const module = { exports: {} };
  vm.runInNewContext(compiled, { module, exports: module.exports, require: name => {
    if (name === 'react') return react;
    if (name === 'react/jsx-runtime') return { jsx, jsxs: jsx, Fragment: 'fragment' };
    if (name === './Viewport') return { Viewport: () => null };
    if (name === './SamplePicker') return { SamplePicker: () => null, readSampleMesh: async sample => { calls.push(['readSample', sample.file]); if (sample.file === 'missing.stl') throw new Error('Could not load missing.stl from the bundled samples.'); return new File(['sample bytes'], sample.file); } };
    if (name === '../lib/meshApi') return { meshApi: api };
    throw new Error('Unexpected dependency: ' + name);
  }, window: {}, console, Date, File, localStorage: { removeItem() {} } }, { filename: sourcePath });
  const render = () => { cursor = 0; refCursor = 0; root = module.exports.MeshWorkbench(); return root; };
  const find = predicate => { const found = elements(root).find(predicate); assert.ok(found, 'Expected control not found'); return found; };
  const mode = value => { find(n => n.type === 'input' && n.props.name === 'conversion-mode' && n.props.value === value).props.onChange(); render(); };
  const clickConvert = async () => { find(n => n.type === 'button' && n.props.className === 'convert-button').props.onClick(); await new Promise(resolve => setImmediate(resolve)); };
  render();
  return { calls, states, render, find, mode, clickConvert, root: () => root };
}
(async () => {
  let tests = 0;
  const preparing = harness({ ...baseJob, status: 'preparing', operation: 'prepare', source_preview_ready: true,
    progress: { stage: 'repair_crossings', message: 'Repairing recoverable crossings on a working copy', updated_at: Date.now() / 1000 - 45 },
    monitor: { state: 'running', checked_at: Date.now() / 1000 } });
  assert.ok(text(preparing.root()).includes('Preparing mesh for conversion'));
  assert.ok(text(preparing.root()).includes('CAD conversion has not started'));
  assert.ok(text(preparing.root()).includes('rebuilds a working mesh where needed'));
  assert.ok(text(preparing.root()).includes('Elapsed:'));
  assert.ok(text(preparing.root()).includes('Local worker running'));
  assert.ok(text(preparing.root()).includes('Last stage update'));
  assert.ok(text(preparing.root()).includes('12 processed mesh faces'));
  assert.equal(preparing.find(n => n.type === 'button' && n.props.className === 'convert-button').props.disabled, true);
  assert.ok(text(preparing.find(n => n.type === 'button' && n.props.className === 'convert-button')).includes('Preparing mesh'));
  const prepPhase = preparing.find(n => n.props.className === 'processing-status active');
  assert.equal(prepPhase.props['aria-busy'], true);
  assert.ok(preparing.find(n => n.props.className === 'source-file processing'));
  assert.ok(!text(prepPhase).includes('%'), 'No invented completion percentages');
  assert.equal(walkPhaseSteps(prepPhase), 0, 'Preparation does not display a CAD stage checklist');
  assert.ok(text(preparing.find(n => n.props.className === 'cancel-button')).includes('Cancel preparation'));
  preparing.find(n => n.props.className === 'cancel-button').props.onClick();
  await new Promise(resolve => setImmediate(resolve)); preparing.render();
  assert.ok(text(preparing.root()).includes('Mesh preparation cancelled'));
  assert.ok(text(preparing.root()).includes('Reopen the mesh'));
  tests++;
  const h = harness();
  assert.ok(text(h.root()).includes('Ready to convert'));
  assert.ok(text(h.root()).includes('CAD conversion starts when you choose Convert to STEP'));
  assert.equal(elements(h.root()).some(n => n.props.className === 'source-file processing'), false);
  assert.equal(elements(h.root()).some(n => n.props.className === 'progress-spinner'), false);
  tests++;
  const unsafe = harness({ ...baseJob, repair: { status: 'unresolved', changed: false }, source_intersections: { passed: false, message: 'Open boundary needs repair' } });
  assert.ok(text(unsafe.root()).includes('Mesh preparation needs review'));
  assert.ok(text(unsafe.root()).includes('CAD conversion has not started'));
  assert.equal(unsafe.find(n => n.props.className === 'convert-button').props.disabled, true);
  tests++;
  assert.deepEqual(elements(h.root()).filter(n => n.type === 'input' && n.props.name === 'conversion-mode').map(n => n.props.value), ['analytic', 'mesh', 'faceted']);
  assert.ok(text(h.root()).includes('Smooth (recommended)'));
  const advanced = h.find(n => n.type === 'details' && n.props.className?.includes('advanced-settings'));
  assert.equal(advanced.props.open, undefined, 'Advanced settings must start collapsed');
  assert.equal(h.find(n => n.type === 'select').props.value, 'auto');
  assert.equal(elements(h.root()).filter(n => n.type === 'option').length, 7, 'All existing recovery methods must remain available');
  assert.ok(text(h.root()).includes('12 processed mesh faces'));
  assert.ok(text(h.root()).includes('Millimeters'));
  tests++;
  await h.clickConvert();
  let call = h.calls.find(x => x[0] === 'convert');
  assert.equal(call[2], 'analytic'); assert.equal(call[4], 'auto'); assert.equal(call[5].max_deviation_mm, .1);
  tests++;
  for (const mode of ['mesh', 'faceted']) {
    const fixture = harness(); fixture.mode(mode); await fixture.clickConvert();
    call = fixture.calls.find(x => x[0] === 'convert');
    assert.equal(call[2], mode); assert.equal(call[3], undefined); assert.equal(call[4], 'generic'); assert.equal(call[5], undefined);
    assert.equal(elements(fixture.root()).some(n => n.type === 'details' && n.props.className?.includes('advanced-settings')), false);
    tests++;
  }
  const feature = harness();
  feature.find(n => n.type === 'select').props.onChange({ target: { value: 'smooth_dome' } }); feature.render();
  feature.find(n => n.type === 'input' && n.props['aria-label'] === 'Dome height (mm)').props.onChange({ target: { value: '5' } });
  feature.mode('mesh'); await feature.clickConvert();
  call = feature.calls.find(x => x[0] === 'convert');
  assert.equal(call[4], 'generic'); assert.equal(call[5], undefined, 'Hidden Smooth feature options must not leak into Strict mode');
  tests++;
  const threaded = harness();
  for (const [label, value] of [['Thread pitch', '1.5'], ['Head diameter', '16'], ['Overall length', '34.8']]) {
    const field = threaded.find(n => n.type === 'label' && text(n).startsWith(label));
    elements(field).find(n => n.type === 'input').props.onChange({ target: { value } }); threaded.render();
  }
  assert.equal(elements(threaded.root()).some(n => n.type === 'select'), false, 'Confirmed thread dimensions replace the method selector');
  await threaded.clickConvert(); call = threaded.calls.find(x => x[0] === 'convert');
  assert.equal(call[4], 'generic'); assert.equal(call[5], undefined);
  assert.deepEqual(JSON.parse(JSON.stringify(call[3])), { thread_pitch_mm: 1.5, head_diameter_mm: 16, overall_length_mm: 34.8 });
  tests++;
  const sample = harness(null);
  sample.find(n => n.type === 'button' && n.props.className === 'sample-button').props.onClick(); sample.render();
  assert.ok(text(sample.root()).includes('Browse samples'));
  sample.find(n => n.props.onPick && n.props.onClose).props.onPick({ name: 'Bolt', file: 'Bolt_Test.stl', kind: 'bolt' });
  await new Promise(resolve => setImmediate(resolve)); sample.render();
  assert.equal(sample.calls[0][0], 'sample'); assert.ok(text(sample.root()).includes('Bolt_Test.stl'));
  await sample.clickConvert(); call = sample.calls.find(x => x[0] === 'convert');
  assert.equal(call[4], 'generic'); assert.equal(call[3].thread_pitch_mm, 1.5);
  tests++;
  for (const filename of ['Lotus-Petal.stl', 'Twisted-Flower-Vase.stl']) {
    const picker = harness();
    picker.find(n => n.type === 'button' && n.props.className === 'sample-button').props.onClick(); picker.render();
    picker.find(n => n.props.onPick && n.props.onClose).props.onPick({ name: filename, file: filename, kind: 'mesh' });
    await new Promise(resolve => setImmediate(resolve)); picker.render();
    assert.equal(picker.calls[0][0], 'readSample'); assert.deepEqual(picker.calls[1], ['upload', filename]);
    await picker.clickConvert(); call = picker.calls.find(x => x[0] === 'convert');
    assert.equal(call[2], 'analytic'); assert.equal(call[4], 'auto'); assert.equal(call[3], undefined);
    tests++;
  }
  const missing = harness();
  missing.find(n => n.type === 'button' && n.props.className === 'sample-button').props.onClick(); missing.render();
  missing.find(n => n.props.onPick && n.props.onClose).props.onPick({ name: 'Missing', file: 'missing.stl', kind: 'mesh' });
  await new Promise(resolve => setImmediate(resolve)); missing.render();
  assert.ok(text(missing.root()).includes('Could not load missing.stl from the bundled samples.'));
  assert.ok(text(missing.root()).includes('box.stl'), 'Failed sample selection must preserve the current workspace');
  tests++;
  const running = harness({ ...baseJob, status: 'running' });
  assert.ok(running.find(n => n.props.className === 'source-file processing'));
  assert.ok(text(running.root()).includes('Converting mesh to CAD'));
  assert.ok(text(running.root()).includes('Elapsed:'));
  assert.ok(text(running.find(n => n.props.className === 'cancel-button')).includes('Cancel conversion'));
  running.find(n => n.type === 'button' && n.props.className === 'cancel-button').props.onClick();
  await new Promise(resolve => setImmediate(resolve)); running.render();
  assert.deepEqual(running.calls[0], ['cancel', 'source-job']);
  assert.ok(text(running.root()).includes('Conversion cancelled'));
  tests++;
  const ready = harness({ ...baseJob, status: 'running', step_ready: true, step_download_ready: true });
  const download = ready.find(n => n.type === 'a' && n.props.className === 'download-step');
  assert.equal(download.props.href, '/api/mesh/jobs/source-job/download/step');
  assert.ok(text(ready.root()).includes('STEP ready'));
  assert.ok(text(ready.root()).includes('Download STEP now while the optional preview finishes'));
  const completed = harness({ ...baseJob, status: 'complete', step_ready: true, step_download_ready: true, quality: { criteria_policy: 'planar_source_fidelity', acceptance: { accepted: true, valid_complete_solid: true, sampled_fidelity_within_target: true }, representation: { classification: 'planar_mesh_reconstruction' }, step_quality: { surface_type_counts: { plane: 6 }, free_edges: 0, volume_relative_error: 0 }, fidelity: { mesh_to_step_proxy: { max_mm: 0 }, step_surface_to_mesh: { max_mm: 0 } } } });
  assert.ok(text(completed.root()).includes('6 CAD faces'));
  assert.ok(completed.find(n => n.props.className === 'download-step'));
  assert.equal(elements(completed.root()).some(n => n.props.className === 'source-file processing'), false);
  tests++;
  tests++;
  const warning = harness({ ...baseJob, status: 'rejected', step_ready: true, step_download_ready: true,
    step_download: { allowed: true, warning_required: true, above_tolerance: true, check_results: [
      { check: 'valid_complete_solid', label: 'Closed solid validity', status: 'failed' },
      { check: 'sampled_fidelity_within_target', label: 'Sampled mesh-to-CAD fit', status: 'failed' }] } });
  assert.equal(text(warning.find(n => n.props.className === 'download-step')), 'Download STEP anyway');
  assert.ok(text(warning.root()).includes('Closed solid validity'));
  assert.ok(!text(warning.root()).includes('Standard solid validity, topology and geometry integrity checks passed'));
  tests++;
  const failed = harness({ ...baseJob, status: 'failed', error: 'Unsupported rim. No STEP is approved. Choose Auto.' });
  assert.ok(text(failed.root()).includes('Unsupported rim. No STEP is approved. Choose Auto.'));
  assert.equal(elements(failed.root()).some(n => n.type === 'a' && n.props.className === 'download-step'), false);
  tests++;
  const css = fs.readFileSync(path.join(__dirname, '../src/styles.css'), 'utf8');
  assert.ok(css.includes('.source-file.processing > span { animation: mesh-pulse'));
  assert.ok(css.includes('.processing-status.active .progress-spinner'));
  assert.ok(css.includes('prefers-reduced-motion: reduce'));
  tests++;
  console.log(`${tests} streamlined-menu control and request-payload checks passed`);
})().catch(error => { console.error(error); process.exitCode = 1; });
