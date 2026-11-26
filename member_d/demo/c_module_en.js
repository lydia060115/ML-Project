/* Member C's embeddable quota control. Call mountCQuotaModule(element, replayData). */
(function () {
  const budgets = [5, 10, 20];
  const colors = { EDF: '#8b95a6', Logistic: '#6d91c2', ETA: '#f59f45', C: '#27b29b', C_NO_WL: '#ef6a52' };
  const LABELS = { C: 'C · LightGBM classifier (with courier_open_orders)', C_NO_WL: 'D · LightGBM classifier (without courier_open_orders)' };
  const number = new Intl.NumberFormat('zh-CN');
  const pct = (value) => (value * 100).toFixed(2) + '%';


  var MODELS = [
    { id: 'A', label: 'A · Logistic regression', short: 'A', title: 'A', col: 'Overdue prob.', curve: 'Logistic' },
    { id: 'B', label: 'B · LightGBM ETA regression', short: 'B', title: 'B', col: 'Expected overshoot', curve: 'ETA' },
    { id: 'C', label: 'C · LightGBM classifier (with courier_open_orders)', short: 'C', title: 'C', col: 'Overdue prob.', curve: 'C' },
    { id: 'D', label: 'D · LightGBM classifier (without courier_open_orders)', short: 'D', title: 'D', col: 'Overdue prob.', curve: 'C_NO_WL' }
  ];
  var MODEL_COLOR = { A: '#6d91c2', B: '#f59f45', C: '#27b29b', D: '#ef6a52' };

  function modelDef(id) {
    for (var i = 0; i < MODELS.length; i++) if (MODELS[i].id === id) return MODELS[i];
    return MODELS[2];
  }
  function curModel() { return modelDef(window.__MODEL || 'C'); }

  function modelMenu() {
    var cur = curModel(), open = !!window.__MDL_OPEN;
    var items = MODELS.map(function (m) {
      return '<button type="button" role="option" data-model="' + m.id + '" aria-selected="' + (m.id === cur.id) + '">' +
             '<i style="background:' + MODEL_COLOR[m.id] + '"></i>' + m.label +
             (m.id === cur.id ? '<em>current</em>' : '') + '</button>';
    }).join('');
    return '<div class="mdl' + (open ? ' open' : '') + '">' +
           '<button type="button" id="mdl-btn" class="mdl-btn" aria-haspopup="listbox" aria-expanded="' + open + '">' +
           '<i style="background:' + MODEL_COLOR[cur.id] + '"></i>' + cur.label +
           '<span class="mdl-caret">▾</span></button>' +
           '<div class="mdl-list" role="listbox">' + items + '</div></div>';
  }

  function modelRows(round, budget, model) {
    var L = window.MLISTS;
    if (L && L.rounds) {
      for (var i = 0; i < L.rounds.length; i++) {
        var r = L.rounds[i];
        if (String(r.region) === String(round.region_id) && String(r.snapshot) === String(round.snapshot)) {
          var rows = (r.models[model] || {})[String(budget)];
          if (rows && rows.length) return rows;
        }
      }
    }
    return round.lists[budget];
  }

  var MTX_ORDER = ['EDF', 'LOGIT', 'ETA', 'C', 'D_NO_WL'];
  var MTX_COLOR = { EDF: '#8b95a6', LOGIT: '#6d91c2', ETA: '#f59f45', C: '#27b29b', D_NO_WL: '#ef6a52' };
  var MTX_LABEL = { coverage: 'coverage', precision: 'hit rate', lead: 'lead time' };
  var MTX_FMT = {
    coverage: function (v) { return (v * 100).toFixed(1) + '%'; },
    precision: function (v) { return (v * 100).toFixed(2) + '%'; },
    lead: function (v) { return Math.round(v) + ' min'; }
  };
  var MTX_AXIS = {
    coverage: { lo: 0.70, hi: 1.00, step: 0.10 },
    precision: { lo: 0.020, hi: 0.060, step: 0.010 },
    lead: { lo: 60, hi: 210, step: 30 }
  };

  function metricTabs() {
    var cur = (window.__MTX && window.__MTX.metric) || 'coverage';
    return ['coverage', 'precision', 'lead'].map(function (m) {
      return '<button type="button" data-metric="' + m + '" aria-pressed="' +
             (m === cur) + '">' + MTX_LABEL[m] + '</button>';
    }).join('');
  }

  function metricChart(curves, active) {
    var SC = window.SCMP, metric = (window.__MTX && window.__MTX.metric) || 'coverage';
    var ax = MTX_AXIS[metric] || MTX_AXIS.coverage;
    var KS = ['5', '10', '20'];
    var val = function (n, k) {
      var r = SC.full[n][k];
      if (metric === 'coverage') return r.coverage;
      if (metric === 'precision') return r.alerts ? r.hits / r.alerts : 0;
      return r.med_lead || 0;
    };
    var xs = [52, 176, 320], yT = 16, yB = 168;
    var HL = curModel().curve;
    var Y = function (v) { return yB - (yB - yT) * (v - ax.lo) / (ax.hi - ax.lo); };

    // when several lines share the same value at one quota, offset them vertically instead of drawing a single line
    var offs = MTX_ORDER.map(function () { return [0, 0, 0]; });
    KS.forEach(function (k, i) {
      var groups = {};
      MTX_ORDER.forEach(function (n, si) {
        var key = String(Math.round(val(n, k) * 1000));
        (groups[key] = groups[key] || []).push(si);
      });
      Object.keys(groups).forEach(function (key) {
        var list = groups[key];
        if (list.length < 2) return;
        list.forEach(function (si, j) { offs[si][i] = (j - (list.length - 1) / 2) * 7; });
      });
    });

    var grid = '';
    for (var v = ax.lo; v <= ax.hi + ax.step / 1000; v += ax.step) {
      var y = Y(v);
      grid += '<line x1="40" y1="' + y + '" x2="340" y2="' + y + '" stroke="#273a4e" stroke-width="1"/>' +
              '<text x="2" y="' + (y + 4) + '" fill="#9aacbb" font-size="11">' + MTX_FMT[metric](v) + '</text>';
    }

    var series = MTX_ORDER.map(function (name, si) {
      var pts = KS.map(function (k, i) { return xs[i] + ',' + (Y(val(name, k)) + offs[si][i]); }).join(' ');
      var dots = KS.map(function (k, i) {
        var v = val(name, k);
        var r = (name === HL) ? (k === String(active) ? 7 : 5) : 4;
        return '<circle cx="' + xs[i] + '" cy="' + (Y(v) + offs[si][i]) + '" r="' + r + '" fill="' + MTX_COLOR[name] + '">' +
               '<title>' + SC.strategies[name] + ' · K=' + k + ' · ' + MTX_FMT[metric](v) + '</title></circle>';
      }).join('');
      var w = (name === HL) ? 3 : 2;
      return '<polyline points="' + pts + '" fill="none" stroke="' + MTX_COLOR[name] + '" stroke-width="' + w + '"/>' + dots;
    }).join('');

    var xlab = KS.map(function (k, i) {
      return '<text x="' + xs[i] + '" y="199" text-anchor="middle" fill="#b7c7d2" font-size="12">K=' + k + '</text>';
    }).join('');

    return '<svg viewBox="0 0 360 210" role="img" aria-label="alerts vs ' + MTX_LABEL[metric] + '">' +
           grid + series + xlab + '</svg>';
  }

  function lineChart(curves, active) {
    const xs = [52, 176, 320];
    const y = (value) => 172 - (value - 0.7) / 0.3 * 142;
    const grid = [0.7, 0.8, 0.9, 1].map(v =>
      `<line x1="40" y1="${y(v)}" x2="340" y2="${y(v)}" stroke="#273a4e" stroke-width="1"/>
       <text x="4" y="${y(v) + 4}" fill="#9aacbb" font-size="11">${Math.round(v * 100)}%</text>`).join('');
    const series = Object.entries(curves).map(([name, values]) => {
      const points = budgets.map((k, i) => `${xs[i]},${y(values[k].coverage)}`).join(' ');
      const dots = budgets.map((k, i) =>
        `<circle cx="${xs[i]}" cy="${y(values[k].coverage)}" r="${name === 'C' && k === active ? 7 : 4}" fill="${colors[name]}"/>`).join('');
      return `<polyline points="${points}" fill="none" stroke="${colors[name]}" stroke-width="${name === 'C' ? 3 : 2}"/>${dots}`;
    }).join('');
    return `<svg viewBox="0 0 360 210" role="img" aria-label="alerts vs coverage">
      ${grid}${series}${budgets.map((k, i) => `<text x="${xs[i]}" y="199" text-anchor="middle" fill="#b7c7d2" font-size="12">K=${k}</text>`).join('')}
    </svg>`;
  }

  function barChart(curve, active) {
    const max = Math.max(...budgets.map(k => curve[k].alerts));
    return `<svg viewBox="0 0 360 210" role="img" aria-label="alerts issued per quota">
      ${budgets.map((k, i) => {
        const h = 143 * curve[k].alerts / max;
        const x = 60 + i * 112;
        return `<rect x="${x}" y="${174 - h}" width="56" height="${h}" rx="5" fill="${k === active ? '#27b29b' : '#4a7285'}"/>
          <text x="${x + 28}" y="${165 - h}" text-anchor="middle" fill="#dcebf0" font-size="11">${number.format(curve[k].alerts)}</text>
          <text x="${x + 28}" y="199" text-anchor="middle" fill="#b7c7d2" font-size="12">K=${k}</text>`;
      }).join('')}
    </svg>`;
  }

  window.mountCQuotaModule = function (root, data) {
    if (!root || !data || data.protocol !== 'lade-p-sh-pickup-alert-v1') throw new Error('Invalid C replay data');
    let budget = 10;
    let roundIndex = 0;
    let revealed = false;
    root.classList.add('c-quota');

    function render() {
      const round = data.rounds[roundIndex];
      const MK = curModel();
      const current = data.curves[MK.curve][budget];
      const previous = budget === 5 ? null : data.curves[MK.curve][budget === 10 ? 5 : 10];
      const extra = previous ? current.hits - previous.hits : 0;
      const rows = modelRows(round, budget, MK.id);
      root.innerHTML = `<div class="c-quota__head"><div><p class="eyebrow">DS4023 · Historical Validation Replay</p>
        <h1>Pickup Overdue Alert · Quota Control</h1><p>Ranked by predicted overdue probability; at most K alerts per region per half-hour.</p></div>
        ${modelMenu()}</div>
        <div class="c-quota__controls"><label>Region &amp; snapshot <select id="c-round">${data.rounds.map((r, i) =>
          `<option value="${i}" ${i === roundIndex ? 'selected' : ''}>Region ${r.region_id} · ${r.snapshot}</option>`).join('')}</select></label>
        <div><span class="control-label">Follow-up quota</span><div class="budget-tabs">${budgets.map(k =>
          `<button type="button" data-budget="${k}" aria-pressed="${k === budget}">K=${k}</button>`).join('')}</div></div></div>
        <div class="c-quota__stats"><div><span>Overdue order coverage</span><strong>${pct(current.coverage)}</strong></div>
          <div><span>Alerts issued</span><strong>${number.format(current.alerts)}</strong></div>
          <div><span>${previous ? `Extra found vs K=${budget === 10 ? 5 : 10}` : 'Confirmed overdue orders'}</span><strong>${number.format(previous ? extra : current.hits)} orders</strong></div></div>
        <div class="c-quota__charts"><section><div class="mtx-inline"><h2>Alerts vs ${MTX_LABEL[(window.__MTX || {}).metric || "coverage"]}</h2><div class="mtx-tabs">${metricTabs()}</div></div>${metricChart(data.curves, budget)}
          <div class="legend">${Object.entries(colors).map(([name, color]) => `<span><i style="background:${color}"></i>${LABELS[name] || name}</span>`).join('')}</div></section>
          <section><h2>${MK.short} · alerts issued</h2>${barChart(data.curves[MK.curve], budget)}</section></div>
        <section class="c-quota__list"><div class="list-head"><div><h2>Priority list · ${MK.title}</h2>
          <p>Region ${round.region_id} · ${round.snapshot} · replayed under the one-alert-per-order rule</p></div>
          <button type="button" id="c-reveal">${revealed ? 'Hide results' : 'Reveal results'}</button></div>
          <div class="table-wrap"><table><thead><tr><th>Rank</th><th>Order ID</th><th>${MK.col}</th><th>To deadline</th><th>Outcome</th></tr></thead><tbody>
          ${rows.map((r, i) => `<tr><td>${i + 1}</td><td>${r.order_id}</td><td>${r.score_text != null ? r.score_text : pct(r.probability)}</td>
            <td>${r.remaining_minutes != null ? r.remaining_minutes : r.remain_min} min</td><td>${revealed ? (r.outcome === 'late' ? '<b class="late">Overdue</b>' : r.outcome === 'unknown' ? 'Unknown' : 'On time') : '—'}</td></tr>`).join('')}
          </tbody></table></div></section><p class="c-quota__note">Chart built on the unified validation set 2022-08-20 → 2022-09-24; coverage denominator = 7,218 known-overdue orders that entered the pool. Post-alert improvement cannot be inferred from replay.</p>`;
      root.querySelector('#c-round').addEventListener('change', event => { roundIndex = Number(event.target.value); revealed = false; render(); });
      root.querySelectorAll('[data-budget]').forEach(button => button.addEventListener('click', () => { budget = Number(button.dataset.budget); revealed = false; render(); }));
      root.querySelector('#c-reveal').addEventListener('click', () => { revealed = !revealed; render(); });
      var mb = root.querySelector('#mdl-btn'), ml = root.querySelector('.mdl-list');
      if (mb && ml) {
        mb.addEventListener('click', e => { e.stopPropagation(); window.__MDL_OPEN = !window.__MDL_OPEN;
          mb.parentNode.classList.toggle('open', !!window.__MDL_OPEN); });
        ml.querySelectorAll('[data-model]').forEach(it => it.addEventListener('click', e => {
          e.stopPropagation(); window.__MODEL = it.dataset.model; window.__MDL_OPEN = false; render(); }));
      }
    }
    window.__C_RERENDER = render;
    render();
  };
})();
