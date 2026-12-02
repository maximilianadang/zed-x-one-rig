const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const source = fs.readFileSync(process.argv[2], 'utf8');
const fn = source.slice(source.indexOf('function renderOptics('), source.indexOf('async function refreshStatus('));
const label = {};
const context = vm.createContext({mode: 'live', elements: {'optics-stat': label}});
vm.runInContext(fn, context);
const values = {OPTICS_STATE: 'configured', OPTICS_auto_exposure_gain: 'true',
  OPTICS_exposure_time: '16000', OPTICS_auto_exposure_time_range_min: '28',
  OPTICS_auto_exposure_time_range_max: '30000', OPTICS_analog_gain: '1255',
  OPTICS_digital_gain: '1', OPTICS_exposure_compensation: '50', OPTICS_grab_frame_rate: '15'};
context.renderOptics({...values, OPTICS_actual_exposure_us: '2400'});
assert.match(label.textContent, /Exposure 2.4 ms · Auto/);
assert.doesNotMatch(label.textContent, /16 ms/);
context.renderOptics({...values, OPTICS_actual_exposure_us: '7300'});
assert.match(label.textContent, /Exposure 7.3 ms/);
context.renderOptics({...values, OPTICS_auto_exposure_gain: 'false', OPTICS_actual_exposure_us: '16000'});
assert.match(label.textContent, /Exposure 16 ms · Manual/);
context.renderOptics(values);
assert.match(label.textContent, /Exposure —/);
assert.doesNotMatch(label.textContent, /16 ms|unavailable/);
context.renderOptics({OPTICS_STATE: 'unavailable'});
assert.equal(label.textContent, 'Exposure —');
context.renderOptics({...values, STATE: 'STOPPED'});
assert.equal(label.textContent, 'Exposure —');
context.mode = 'replay';
context.renderOptics(values);
assert.match(label.textContent, /Replay/);
console.log('Optics footer tests passed: auto/manual/unavailable/stopped/replay');
