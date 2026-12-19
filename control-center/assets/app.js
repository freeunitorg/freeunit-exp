"use strict";

// Renders /state.json with textContent only.  The text of the state file is
// never parsed as HTML.
(function () {
  var FAST_MS = 5000;
  var SLOW_MS = 30000;
  var STALE_MS = 60000;
  var MAX_ROWS = 200;

  function el(id) { return document.getElementById(id); }

  function put(node, value) {
    node.textContent = value === undefined || value === null ? "" : String(value);
  }

  function clear(node) {
    while (node.firstChild) { node.removeChild(node.firstChild); }
  }

  function pair(list, name, value) {
    var dt = document.createElement("dt");
    var dd = document.createElement("dd");
    put(dt, name);
    put(dd, value);
    list.appendChild(dt);
    list.appendChild(dd);
    return dd;
  }

  function cell(row, value, cls) {
    var td = document.createElement("td");
    put(td, value);
    if (cls) { td.className = cls; }
    row.appendChild(td);
  }

  function word(value) {
    return typeof value === "string" ? value.replace(/[^a-z-]/g, "") : "";
  }

  function render(state) {
    var pipeline = el("pipeline");
    var queue = el("queue");
    var agents = el("agents");
    var stops = el("stops");
    var info = state.pipeline || {};
    var q = state.queue || {};
    var i;

    clear(pipeline); clear(queue); clear(agents); clear(stops);

    pair(pipeline, "State", info.state).className = word(info.state);
    pair(pipeline, "Reason", info.reason);
    pair(queue, "Depth", q.depth);
    pair(queue, "Oldest (s)", q.oldest_age_s);

    var list = Array.isArray(state.agents) ? state.agents.slice(0, MAX_ROWS) : [];
    for (i = 0; i < list.length; i++) {
      var row = document.createElement("tr");
      var a = list[i] || {};
      cell(row, a.id);
      cell(row, a.role);
      cell(row, a.circuit);
      cell(row, a.status, word(a.status));
      cell(row, a.last_seen);
      agents.appendChild(row);
    }

    var halts = Array.isArray(state.stops) ? state.stops.slice(0, MAX_ROWS) : [];
    for (i = 0; i < halts.length; i++) {
      var li = document.createElement("li");
      var s = halts[i] || {};
      put(li, (s.at || "") + " " + (s.reason || ""));
      stops.appendChild(li);
    }

    var status = el("status");
    var age = Date.now() - Date.parse(state.updated);
    if (isNaN(age)) {
      put(status, "Updated: unknown");
      status.className = "stale";
    } else if (age > STALE_MS) {
      put(status, "Stale: updated " + Math.round(age / 1000) + " s ago");
      status.className = "stale";
    } else {
      put(status, "Updated " + Math.round(age / 1000) + " s ago");
      status.className = "";
    }
  }

  function fail(message) {
    var status = el("status");
    put(status, "No state: " + message);
    status.className = "stale";
  }

  function tick() {
    fetch("/state.json", { cache: "no-cache" })
      .then(function (response) {
        if (!response.ok) { throw new Error("HTTP " + response.status); }
        return response.json();
      })
      .then(render)
      .catch(function (error) { fail(error.message); })
      .then(function () {
        setTimeout(tick, document.hidden ? SLOW_MS : FAST_MS);
      });
  }

  tick();
}());
