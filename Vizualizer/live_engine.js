/* Role 4 demo runtime. No dependencies; works in a browser and in Node.
 * Replace the router adapter with participant 2's synchronous implementation.
 * The reference evaluator and its fastestPath are deliberately not called here.
 */
(function (root) {
  "use strict";
  const copy = value => JSON.parse(JSON.stringify(value));
  const EPS = 1e-9;
  const index = items => Object.fromEntries(items.map(item => [item.id, item]));

  function ensureRoadIsFree(states, edgeIds) {
    const van = Object.values(states).find(state => edgeIds.includes(state.active?.edge_id));
    if (van) throw Error("Road occupied by " + van.truck_id + ". Try again after it leaves.");
  }

  const demoRouter = {
    name: "Demo Dijkstra · replaceable adapter",
    path({caseData, source, target, closed}) {
      const outgoing = {};
      for (const edge of caseData.edges) (outgoing[edge.from] ||= []).push(edge);
      const queue = [[0, 0, source]], best = new Map([[source, [0, 0]]]), parent = new Map();
      while (queue.length) {
        queue.sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[2].localeCompare(b[2]));
        const [minutes, km, node] = queue.shift(), known = best.get(node);
        if (minutes !== known[0] || km !== known[1]) continue;
        if (node === target) {
          const edges = [];
          for (let cursor = target; cursor !== source;) {
            const edge = parent.get(cursor); edges.unshift(edge.id); cursor = edge.from;
          }
          return {edge_ids: edges, minutes, km};
        }
        for (const edge of outgoing[node] || []) {
          if (closed.has(edge.id)) continue;
          const cost = [minutes + edge.travel_minutes[caseData.period], km + edge.distance_km];
          const old = best.get(edge.to) || [Infinity, Infinity];
          if (cost[0] < old[0] || (cost[0] === old[0] && cost[1] < old[1])) {
            best.set(edge.to, cost); parent.set(edge.to, edge); queue.push([...cost, edge.to]);
          }
        }
      }
      return null;
    }
  };

  class LiveSimulation {
    constructor(caseData, solution, router = demoRouter) {
      if (!caseData || caseData.version !== 2 || !Array.isArray(caseData.edges) || !Array.isArray(caseData.stations) || !Array.isArray(caseData.trucks) || !Number.isFinite(caseData.deadline_minutes) || caseData.deadline_minutes <= 0) throw Error("Expected a valid version 2 case.");
      for (const edge of caseData.edges) {
        if (!Number.isFinite(edge.distance_km) || edge.distance_km <= 0 || !Number.isFinite(edge.travel_minutes?.[caseData.period]) || edge.travel_minutes[caseData.period] <= 0) throw Error("Edge weights must be positive and finite.");
      }
      if (!solution || Object.keys(solution).join() !== "routes" || !Array.isArray(solution.routes)) throw Error("Expected {routes: [...]}.");
      this.caseData = copy(caseData); this.solution = copy(solution); this.router = router;
      this.edges = index(caseData.edges); this.stations = index(caseData.stations);
      this.stock = Object.fromEntries(caseData.stations.map(s => [s.id, s.available]));
      this.events = copy(caseData.events || []).sort((a, b) => a.at_minute - b.at_minute);
      this.nextEvent = 0; this.time = 0; this.closed = new Set(); this.log = []; this.closures = [];
      this.states = Object.create(null); this.plans = Object.create(null);
      if (!solution || Object.keys(solution).join() !== "routes" || !Array.isArray(solution.routes)) throw Error("Expected {routes: [...]}.");
      const trucks = index(caseData.trucks);
      for (const route of solution.routes) {
        if (!trucks[route.truck_id] || this.plans[route.truck_id] || !Array.isArray(route.stops)) throw Error("Unknown or duplicate truck, or invalid stops.");
        for (const stop of route.stops) {
          if (!this.stations[stop.station_id] || [stop.pickup === undefined ? 0 : stop.pickup, stop.drop === undefined ? 0 : stop.drop].some(n => !Number.isInteger(n) || n < 0)) throw Error("Invalid stop or scooter quantity.");
        }
        this.plans[route.truck_id] = route.stops;
      }
      for (const truck of caseData.trucks) {
        this.states[truck.id] = {truck_id: truck.id, node: truck.start_node_id, load: truck.initial_load || 0,
          capacity: truck.capacity, minutes: 0, distance_km: 0, edge_ids: [], traversals: [], visits: [],
          stop_index: 0, leg_start: 0, remaining: null, active: null, reroutes: [], unserved_stops: [], done: false};
      }
      this._scheduled();
      for (const state of this._ordered()) this._dispatch(state);
    }
    _ordered() { return Object.keys(this.states).sort().map(id => this.states[id]); }
    _log(type, data) { this.log.push({at_minute: this.time, type, ...data}); }
    _scheduled() {
      while (this.nextEvent < this.events.length && this.events[this.nextEvent].at_minute <= this.time + EPS) {
        this._close(this.events[this.nextEvent++].edge_ids, "scheduled");
      }
    }
    _close(ids, origin) {
      const fresh = ids.filter(id => !this.closed.has(id));
      if (fresh.some(id => !this.edges[id])) throw Error("Unknown road closure edge.");
      if (!fresh.length) return;
      fresh.forEach(id => this.closed.add(id));
      const event = {at_minute: this.time, edge_ids: [...fresh], origin};
      this.closures.push(event); this._log("closure", {edge_ids: [...fresh], origin});
      for (const state of this._ordered()) {
        if (state.active && fresh.includes(state.active.edge_id)) this._log("finish_edge", {
          truck_id: state.truck_id, edge_id: state.active.edge_id, arrive_minute: state.active.arrive_minute});
      }
    }
    closeRoad(ids) {
      if (this.finished) throw Error("This run is finished. Start a new live run.");
      if (this.time <= 0) throw Error("Start the simulation first: closure time must be positive.");
      const edges = [...new Set(ids)];
      ensureRoadIsFree(this.states, edges);
      this._close(edges, "manual");
      return this;
    }
    _path(state, target) {
      // Future event times are intentionally not visible to the router.
      const routingCase = {...this.caseData, events: []};
      const result = this.router.path({caseData: routingCase, source: state.node, target,
        closed: new Set(this.closed), departure_minute: this.time});
      if (result === null) return null;
      if (!result || !Array.isArray(result.edge_ids)) throw Error("Router must return {edge_ids: [...]} or null.");
      let node = state.node;
      for (const id of result.edge_ids) {
        const edge = this.edges[id];
        if (!edge || edge.from !== node || this.closed.has(id)) throw Error("Router returned a disconnected/closed edge: " + id);
        node = edge.to;
      }
      if (node !== target) throw Error("Router path does not reach destination.");
      return [...result.edge_ids];
    }
    _dispatch(state) {
      if (state.active || state.done) return;
      const stops = this.plans[state.truck_id] || [];
      while (state.stop_index < stops.length) {
        const stop = stops[state.stop_index], target = this.stations[stop.station_id].node_id;
        if (state.node === target) {
          const pickup = stop.pickup || 0, drop = stop.drop || 0;
          if (drop > state.load || pickup > this.stock[stop.station_id] + drop || state.load - drop + pickup > state.capacity) throw Error(state.truck_id + ": invalid pickup or drop.");
          state.load += pickup - drop; this.stock[stop.station_id] += drop - pickup;
          const visit = {station_id: stop.station_id, at_minute: this.time, pickup, drop,
            load_after: state.load, edges_traversed: state.edge_ids.length};
          state.visits.push(visit); this._log("stop", {truck_id: state.truck_id, ...visit});
          state.stop_index++; state.remaining = null; state.leg_start = state.edge_ids.length;
          continue;
        }
        const previous = state.remaining;
        {
          // Recompute from each reached junction, just like the evaluator.
          // This also resolves equal-time routes using the current suffix costs.
          state.remaining = this._path(state, target);
          if (previous !== null && previous.some(id => this.closed.has(id))) {
            const change = {at_minute: this.time, node_id: state.node, station_id: stop.station_id,
              old_edge_ids: [...previous], closed_edge_ids: previous.filter(id => this.closed.has(id)),
              new_edge_ids: state.remaining === null ? null : [...state.remaining]};
            state.reroutes.push(change); this._log("reroute", {truck_id: state.truck_id, ...change});
          }
        }
        if (state.remaining === null) {
          state.unserved_stops = stops.slice(state.stop_index).map(s => s.station_id);
          state.done = true; this._log("unreachable", {truck_id: state.truck_id, station_id: stop.station_id}); return;
        }
        const id = state.remaining.shift(), edge = this.edges[id];
        const arrival = this.time + edge.travel_minutes[this.caseData.period];
        if (arrival > this.caseData.deadline_minutes + EPS) {
          state.unserved_stops = stops.slice(state.stop_index).map(s => s.station_id);
          state.done = true; this._log("deadline", {truck_id: state.truck_id}); return;
        }
        state.active = {edge_id: id, depart_minute: this.time, arrive_minute: arrival};
        state.traversals.push({...state.active}); state.edge_ids.push(id);
        return;
      }
      state.done = true;
    }
    advanceTo(targetTime) {
      if (!Number.isFinite(targetTime) || targetTime < this.time - EPS) throw Error("Simulation time must move forward.");
      while (true) {
        const arrivals = this._ordered().filter(s => s.active).map(s => s.active.arrive_minute);
        const eventTime = this.events[this.nextEvent]?.at_minute ?? Infinity;
        const next = Math.min(eventTime, ...arrivals);
        if (!Number.isFinite(next) || next > targetTime + EPS || this.finished) break;
        this.time = next;
        this._scheduled(); // Closures at a junction apply before the next departure.
        for (const state of this._ordered()) {
          if (state.active && state.active.arrive_minute <= this.time + EPS) {
            const edge = this.edges[state.active.edge_id];
            state.node = edge.to; state.distance_km += edge.distance_km; state.minutes = this.time; state.active = null;
            this._dispatch(state);
          }
        }
      }
      if (!this.finished) this.time = Math.min(targetTime, this.caseData.deadline_minutes);
      return this;
    }
    get finished() { return this._ordered().every(s => s.done); }
    forecast() {
      const clone = Object.assign(Object.create(LiveSimulation.prototype), this);
      clone.states = copy(this.states); clone.stock = {...this.stock}; clone.log = copy(this.log);
      clone.closed = new Set(this.closed); clone.closures = copy(this.closures);
      clone.events = []; clone.nextEvent = 0;
      clone.advanceTo(this.caseData.deadline_minutes);
      return clone;
    }
    metrics() {
      const states = this._ordered(), unmet = this.caseData.stations.reduce((sum, s) => sum + Math.max(0, s.target - this.stock[s.id]), 0);
      const target = this.caseData.stations.reduce((sum, s) => sum + s.target, 0);
      const distance = states.reduce((sum, s) => sum + s.distance_km + (s.active ? this.edges[s.active.edge_id].distance_km * Math.max(0, Math.min(1, (this.time - s.active.depart_minute) / (s.active.arrive_minute - s.active.depart_minute))) : 0), 0);
      return {unmet_target: unmet, target_coverage: target ? 1 - unmet / target : 1,
        distance_km: distance, makespan_minutes: Math.max(0, ...states.map(s => s.active ? this.time : s.minutes)),
        reroute_count: states.reduce((sum, s) => sum + s.reroutes.length, 0),
        complete: this.finished && unmet === 0 && states.every(s => !s.load && !s.unserved_stops.length)};
    }
    exportSolution() {
      if (!this.metrics().complete) throw Error("Solution JSON export requires a complete solution: unfinished paths cannot be represented by stops.");
      return {routes: this._ordered().filter(s => (this.plans[s.truck_id] || []).length).map(state => {
        let previous = 0;
        return {truck_id: state.truck_id, stops: state.visits.map(visit => {
          const edge_ids = state.edge_ids.slice(previous, visit.edges_traversed); previous = visit.edges_traversed;
          return {station_id: visit.station_id, pickup: visit.pickup, drop: visit.drop, edge_ids};
        })};
      })};
    }
    exportCase() { return {...copy(this.caseData), events: this.closures.map(({at_minute, edge_ids}) => ({at_minute, edge_ids}))}; }
  }
  const api = {LiveSimulation, demoRouter, ensureRoadIsFree};
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.ScooterLive = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
