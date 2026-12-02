const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {spawnSync} = require('node:child_process');
const {LiveSimulation, demoRouter} = require('../live_engine.js');
const root = path.resolve(__dirname, '../..');
const bench = path.join(root, 'Benchmakrs/benchmarks_v2');
const read = p => JSON.parse(fs.readFileSync(p, 'utf8'));
const load = name => [read(path.join(bench, 'cases', name + '.json')), read(path.join(bench, 'reference', name + '.json')).solution];
let count = 0;
function test(name, fn) { fn(); count++; console.log('PASS ' + name); }
function evaluate(caseData, solution) {
  const result = spawnSync('python3', ['-c', 'import json,sys; from Benchmakrs.benchmarks_v2.benchmark import evaluate; data=json.load(sys.stdin); print(json.dumps(evaluate(data[0],data[1])))'], {cwd:root, input:JSON.stringify([caseData, solution]), encoding:'utf8'});
  assert.equal(result.status, 0, result.stderr); return JSON.parse(result.stdout);
}
function metricsMatch(actual, expected) {
  for (const key of ['complete', 'unmet_target', 'distance_km', 'makespan_minutes']) {
    if (typeof actual[key] === 'number') assert.ok(Math.abs(actual[key] - expected[key]) < 1e-8, key + ': ' + actual[key] + ' != ' + expected[key]);
    else assert.equal(actual[key], expected[key], key);
  }
}
for (const name of fs.readdirSync(path.join(bench, 'reference')).map(f => f.replace('.json',''))) {
  test('reference parity / explicit export: ' + name, () => {
    const [caseData, solution] = load(name);
    // Live mode intentionally routes the given stops, rather than replaying edge_ids.
    const stopPlan = {routes: solution.routes.map(r => ({truck_id:r.truck_id, stops:r.stops.map(({edge_ids, ...s})=>s)}))};
    const engine = new LiveSimulation(caseData, stopPlan).advanceTo(caseData.deadline_minutes);
    const automatic = evaluate(caseData, stopPlan);
    metricsMatch(engine.metrics(), automatic);
    assert.equal(engine.metrics().reroute_count, automatic.reroute_count);
    metricsMatch(engine.metrics(), evaluate(engine.exportCase(), engine.exportSolution()));
  });
}
test('manual closure keeps completed actions, active edge and cargo', () => {
  const [caseData, solution] = load('edge_closure_detour'); caseData.events = [];
  const engine = new LiveSimulation(caseData, solution).advanceTo(1);
  const before = JSON.stringify(engine.states.v0.traversals), stock = {...engine.stock};
  engine.closeRoad(['X_D','D_X']);
  assert.equal(engine.time, 1); assert.equal(JSON.stringify(engine.states.v0.traversals), before);
  assert.deepEqual(engine.stock, stock); assert.equal(engine.states.v0.load, 6);
  assert.equal(engine.states.v0.reroutes.length, 0);
  engine.advanceTo(2); assert.deepEqual(engine.states.v0.reroutes[0].new_edge_ids, ['X_C','C_D']);
  engine.advanceTo(180); metricsMatch(engine.metrics(), {complete:true,unmet_target:0,distance_km:4.9,makespan_minutes:8});
  metricsMatch(engine.metrics(), evaluate(engine.exportCase(), engine.exportSolution()));
});
test('a map road cannot be manually closed until the van leaves it', () => {
  const [caseData, solution] = load('edge_closure_detour'); caseData.events = [];
  const engine = new LiveSimulation(caseData, solution).advanceTo(1);
  const road = ['X_A', 'A_X'];
  const before = JSON.stringify({states:engine.states, log:engine.log, stock:engine.stock});
  assert.throws(() => engine.closeRoad(road), /occupied by v0/);
  assert.equal(engine.time, 1);
  assert.equal(JSON.stringify({states:engine.states, log:engine.log, stock:engine.stock}), before);
  assert.deepEqual([...engine.closed], []);
  assert.deepEqual(engine.closures, []);
  engine.advanceTo(2).closeRoad(road);
  assert.deepEqual([...engine.closed], road);
  assert.equal(engine.closures[0].at_minute, 2);
  engine.advanceTo(180); assert.equal(engine.states.v0.edge_ids[0], 'A_X'); assert.equal(engine.metrics().complete, true);
  metricsMatch(engine.metrics(), evaluate(engine.exportCase(), engine.exportSolution()));
});
test('no future closure is passed to router or changes prefix', () => {
  const [caseData, solution] = load('edge_closure_detour');
  let calls = 0;
  const router = {name:'spy', path(request) {calls++; assert.deepEqual(request.caseData.events, []); return demoRouter.path(request);}};
  const engine = new LiveSimulation(caseData, solution, router);
  const prefix = JSON.stringify(engine.states);
  const forecast = engine.forecast(); assert.equal(forecast.metrics().makespan_minutes, 4);
  assert.equal(JSON.stringify(engine.states), prefix); assert.equal(engine.log.some(e=>e.type==='closure'), false);
  engine.advanceTo(1); assert.equal(engine.closed.has('X_D'), true); assert.ok(calls > 0);
});
test('unreachable reports partial result without teleporting', () => {
  const [caseData, solution] = load('edge_closure_detour'); caseData.events = [];
  const engine = new LiveSimulation(caseData, solution).advanceTo(1).closeRoad(['X_D','X_C','X_A']);
  engine.advanceTo(180); assert.equal(engine.metrics().complete, false); assert.equal(engine.states.v0.node, 'X');
  assert.equal(engine.states.v0.load, 6); assert.deepEqual(engine.states.v0.unserved_stops, ['d']);
  assert.throws(() => engine.exportSolution(), /requires a complete/);
});
test('invalid router path rejected', () => {
  const [caseData, solution] = load('edge_closure_detour');
  assert.throws(()=> new LiveSimulation(caseData, solution, {path:()=>({edge_ids:['D_B']})}), /disconnected/);
});
test('rejects invalid quantities, times and zero-time closures', () => {
  const [caseData, solution] = load('edge_closure_detour');
  for (const value of [false, null, '', -1, 1.5]) {
    const invalid = structuredClone(solution); invalid.routes[0].stops[0].pickup = value;
    assert.throws(() => new LiveSimulation(caseData, invalid), /Invalid stop/);
  }
  const invalidCase = structuredClone(caseData); invalidCase.edges[0].travel_minutes.morning = 0;
  assert.throws(() => new LiveSimulation(invalidCase, solution), /Edge weights/);
  const engine = new LiveSimulation(caseData, solution);
  assert.throws(() => engine.closeRoad(['X_D']), /positive/);
});
console.log(count + ' tests passed');
