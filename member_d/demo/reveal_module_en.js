/* ===========================================================
   D reveal module (reveal_module)
   Same palette as C quota_module; mounts independently, no host pollution.
   API: DReveal.render(container, roundData, k, revealed)
   =========================================================== */
(function (global) {
  var COLOR = { hit: "#27b29b", miss: "#ffae80", out: "#8b95a6", grid: "#294257", text: "#9fb4c1" };

  function fmt(n) { return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ","); }

  function median(arr) {
    if (!arr.length) return null;
    var s = arr.slice().sort(function (a, b) { return a - b; });
    var m = Math.floor(s.length / 2);
    return s.length % 2 ? s[m] : Math.round((s[m - 1] + s[m]) / 2);
  }

  function esc(s) {
    return String(s).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  }

  /* one stacked bar: overdue inside the pool = hits + missed, then 'outside the list' on the right */
  function stackedBar(hit, missed, outside) {
    var total = hit + missed + outside || 1;
    var W = 720, H = 150, y = 42, h = 42;
    var w1 = W * hit / total, w2 = W * missed / total, w3 = W - w1 - w2;
    var g = '';
    g += '<text x="0" y="20" fill="' + COLOR.text + '" font-size="12">Where this round’s overdue orders went</text>';

    g += '<rect x="0" y="' + y + '" width="' + Math.max(w1, 0) + '" height="' + h + '" fill="' + COLOR.hit + '" rx="3"/>';
    g += '<rect x="' + w1 + '" y="' + y + '" width="' + Math.max(w2, 0) + '" height="' + h + '" fill="' + COLOR.miss + '" rx="3"/>';
    g += '<rect x="' + (w1 + w2) + '" y="' + y + '" width="' + Math.max(w3, 0) + '" height="' + h + '" fill="' + COLOR.out + '" rx="3"/>';

    if (w1 > 60) g += '<text x="' + (w1 / 2) + '" y="' + (y + h / 2 + 5) + '" text-anchor="middle" fill="#082825" font-size="14" font-weight="700">Hit ' + hit + '</text>';
    if (w2 > 90) g += '<text x="' + (w1 + w2 / 2) + '" y="' + (y + h / 2 + 5) + '" text-anchor="middle" fill="#3a1e12" font-size="14" font-weight="700">Missed ' + missed + '</text>';
    if (w3 > 90) g += '<text x="' + (w1 + w2 + w3 / 2) + '" y="' + (y + h / 2 + 5) + '" text-anchor="middle" fill="#122637" font-size="14" font-weight="700">Outside ' + outside + '</text>';

    g += '<line x1="0" y1="' + (y + h) + '" x2="' + W + '" y2="' + (y + h) + '" stroke="' + COLOR.grid + '"/>';

    var lx = 0;
    [["Hit", COLOR.hit, hit], ["Missed (no quota)", COLOR.miss, missed], ["Outside (out of sight)", COLOR.out, outside]].forEach(function (d) {
      g += '<circle cx="' + (lx + 5) + '" cy="122" r="5" fill="' + d[1] + '"/>';
      g += '<text x="' + (lx + 16) + '" y="126" fill="' + COLOR.text + '" font-size="12">' + d[0] + ' ' + fmt(d[2]) + '</text>';
      lx += 30 + d[0].length * 12 + String(d[2]).length * 7;
    });
    return '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="where this round’s overdue orders went">' + g + '</svg>';
  }

  function render(mount, data, k, revealed) {
    // each quota k is replayed independently (an alerted order leaves the pool), so the first k rows cannot be sliced out
    var all = (data.lists && data.lists[String(k)]) || (data.candidate_rows || []);
    var rows = all.slice(0, k);
    var hit = rows.filter(function (r) { return r.late; }).length;
    var pool = data.pool || {};
    var poolLate = pool.known_late || 0;
    var missed = Math.max(poolLate - hit, 0);
    var outside = data.out_of_pool_late || 0;
    var leads = rows.filter(function (r) { return r.late && r.lead_min != null; })
                    .map(function (r) { return r.lead_min; });
    var medLead = median(leads);
    var cover = poolLate ? (hit / poolLate * 100) : 0;
    var hitRate = rows.length ? hit / rows.length * 100 : 0;
    var baseRate = (pool.size && poolLate) ? poolLate / pool.size * 100 : 0;

    var html = '';

    html += '<div class="rv-head"><div>';
    html += '<div class="rv-eyebrow">DS4023 · D · Result reveal</div>';
    html += '<h1 class="rv-title">' + esc(data.meta.time_label) + ' · Region ' + esc(data.meta.region) + '</h1>';
    html += '<p class="rv-sub">Ranking: ' + esc(data.meta.strategy) + '</p>';
    html += '<p class="rv-sub">This round has <b>' + fmt(pool.size || 0) + '</b> orders pending, of which <b>' +
            fmt(poolLate) + '</b> end up overdue.</p>';
    html += '</div>';
    html += '<div class="rv-badge">Quota ' + k + ' orders</div></div>';

    if (revealed) {
      html += '<div class="rv-cards">';
      html += '<div class="rv-card"><span class="rv-k">Hits</span><span class="rv-num hit">' + hit + '</span>' +
              '<span class="rv-m">of ' + rows.length + ' alerts, ' + hit + ' were truly overdue</span></div>';
      html += '<div class="rv-card"><span class="rv-k">Missed</span><span class="rv-num miss">' + missed + '</span>' +
              '<span class="rv-m">' + missed + ' more overdue orders in the pool, no quota to reach them</span></div>';
      html += '<div class="rv-card"><span class="rv-k">Lead time (median)</span><span class="rv-num lead">' +
              (medLead != null ? medLead + '<small> min</small>' : '—') + '</span>' +
              '<span class="rv-m">half of the hits were alerted with at least this much time left</span></div>';
      html += '<div class="rv-card"><span class="rv-k">Outside</span><span class="rv-num out">' + outside + '</span>' +
              '<span class="rv-m">that day this region had ' + outside + ' more overdue orders, invisible at this moment</span></div>';
      html += '</div>';
      html += '<div class="rv-charts"><h2>Where this round’s overdue orders went</h2>' + stackedBar(hit, missed, outside) + '</div>';
    }

    var colLabel = (data.meta && data.meta.col_label) || 'Overdue prob.';
    html += '<div class="rv-list"><h2>Recommended list (top ' + k + ' orders)</h2>' +
            '<p>Ranked by “' + esc(colLabel) + '”; outcomes appear only after reveal.</p><table class="rv-table"><thead><tr>' +
            '<th style="width:70px">Rank</th><th>Order ID</th><th style="width:130px">' + esc(colLabel) + '</th>' +
            '<th style="width:120px">Time left</th>' +
            '<th style="width:140px">Outcome</th></tr></thead><tbody>';
    rows.forEach(function (r) {
      var res = '<span class="rv-wait">Pending</span>';
      if (revealed) {
        if (r.outcome === 'unknown') res = '<span class="rv-wait">Unknown</span>';
        else res = r.late ? '<span class="rv-late">Overdue</span>' : '<span class="rv-ok">On time</span>';
      }
      var prob = (r.score_text != null) ? r.score_text
               : ((r.score == null) ? '—' : (r.score * 100).toFixed(2) + '%');
      html += '<tr><td>' + r.rank + '</td><td>' + esc(r.order_id) + '</td><td>' + esc(prob) + '</td><td>' + r.remain_min +
              ' min</td><td>' + res + '</td></tr>';
    });
    html += '</tbody></table></div>';

    if (revealed) {
      html += '<div class="rv-sum">Of <b>' + fmt(poolLate) + '</b> overdue orders in the pool, quota ' + k +
              ' catches <b>' + hit + '</b> orders = <b>' + cover.toFixed(1) + '%</b>' +
              (medLead != null ? '; median lead time of hits <b>' + medLead + ' min</b>' : '') + '.</div>';
      html += '<div class="rv-lift">List precision <b>' + hitRate.toFixed(1) + '%</b> (' + hit + '/' + rows.length +
              '), while only <b>' + baseRate.toFixed(1) + '%</b> of the pool is overdue (' + fmt(poolLate) + '/' +
              fmt(pool.size) + ') — random calling hits only ' + baseRate.toFixed(1) + '%.</div>';
    } else {
      html += '<div class="rv-sum dim">Not revealed yet. The dispatcher sees minutes left and the model’s overdue probability, but not the truth.</div>';
    }

    mount.innerHTML = '<div class="rv-wrap">' + html + '</div>';
  }

  global.DReveal = { render: render };
})(window);
