/* Browser adapter for the local Python simulation. */
(() => {
  "use strict";
  const session = crypto.randomUUID();

  class PythonSimulation {
    constructor(caseData, plan) {
      this.caseData = caseData;
      this.plan = plan;
      this.time = 0;
      this.states = {};
      this.closed = new Set();
      this.log = [];
      this.name = "Python simulator";
    }

    async request(action, data) {
      const response = await fetch("/api/run", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({session, action, ...data}),
        signal: AbortSignal.timeout(10000),
      });
      const state = await response.json();
      if (!response.ok) throw Error(state.error || "Python simulation request failed.");
      this.time = state.time;
      this.finished = state.finished;
      this.states = state.states;
      this.closed = new Set(state.closed);
      this.closures = state.closures;
      this.log = state.log;
      this.result = state;
    }

    async initialize() {
      await this.request("start", {case: this.caseData, plan: this.plan});
      this.plan = this.result.plan;
      this.name = "Python simulator · " + (this.result.algorithm === "astar" ? "A*" : "Dijkstra");
    }

    advanceTo(minute) { return this.request("advance", {minute}); }
    closeRoad(edge_ids) { return this.request("close", {edge_ids}); }
    forecast() {
      const forecast = this.result.forecast;
      return {states: forecast.states, metrics: () => ({...forecast.metrics})};
    }
    metrics() { return this.result.metrics; }
    exportCase() { return this.result.export.caseData; }
    exportSolution() { return this.result.export.solution; }
  }

  window.PythonSimulation = PythonSimulation;
})();
