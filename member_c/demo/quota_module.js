/* Member C's embeddable quota control. Call mountCQuotaModule(element, replayData). */
(function () {
  const budgets = [5, 10, 20];
  const colors = { EDF: '#8b95a6', Logistic: '#6d91c2', ETA: '#f59f45', C: '#27b29b' };
  const number = new Intl.NumberFormat('zh-CN');
  const pct = (value) => (value * 100).toFixed(2) + '%';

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
    return `<svg viewBox="0 0 360 210" role="img" aria-label="名额与超时单覆盖率曲线">
      ${grid}${series}${budgets.map((k, i) => `<text x="${xs[i]}" y="199" text-anchor="middle" fill="#b7c7d2" font-size="12">K=${k}</text>`).join('')}
    </svg>`;
  }

  function barChart(curve, active) {
    const max = Math.max(...budgets.map(k => curve[k].alerts));
    return `<svg viewBox="0 0 360 210" role="img" aria-label="名额与实际提醒数量柱状图">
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
      const current = data.curves.C[budget];
      const previous = budget === 5 ? null : data.curves.C[budget === 10 ? 5 : 10];
      const extra = previous ? current.hits - previous.hits : 0;
      const rows = round.lists[budget];
      root.innerHTML = `<div class="c-quota__head"><div><p class="eyebrow">MEMBER C · 2022 历史验证回放</p>
        <h1>超时预警名额控制</h1><p>按预测超时概率排序，每个区域每半小时最多提醒 K 单。</p></div>
        <span class="badge">LightGBM 二分类</span></div>
        <div class="c-quota__controls"><label>历史区域与时刻 <select id="c-round">${data.rounds.map((r, i) =>
          `<option value="${i}" ${i === roundIndex ? 'selected' : ''}>区域 ${r.region_id} · ${r.snapshot}</option>`).join('')}</select></label>
        <div><span class="control-label">跟进名额</span><div class="budget-tabs">${budgets.map(k =>
          `<button type="button" data-budget="${k}" aria-pressed="${k === budget}">K=${k}</button>`).join('')}</div></div></div>
        <div class="c-quota__stats"><div><span>超时单覆盖率</span><strong>${pct(current.coverage)}</strong></div>
          <div><span>实际提醒数</span><strong>${number.format(current.alerts)}</strong></div>
          <div><span>${previous ? `较 K=${budget === 10 ? 5 : 10} 额外发现` : '确认命中超时单'}</span><strong>${number.format(previous ? extra : current.hits)} 单</strong></div></div>
        <div class="c-quota__charts"><section><h2>名额与覆盖率</h2>${lineChart(data.curves, budget)}
          <div class="legend">${Object.entries(colors).map(([name, color]) => `<span><i style="background:${color}"></i>${name}</span>`).join('')}</div></section>
          <section><h2>C 模型提醒数量</h2>${barChart(data.curves.C, budget)}</section></div>
        <section class="c-quota__list"><div class="list-head"><div><h2>本轮 C 优先名单</h2>
          <p>区域 ${round.region_id} · ${round.snapshot} · 已按全期“每单只提醒一次”规则回放</p></div>
          <button type="button" id="c-reveal">${revealed ? '隐藏结果' : '揭晓实际结果'}</button></div>
          <div class="table-wrap"><table><thead><tr><th>排名</th><th>订单 ID</th><th>超时概率</th><th>距截止</th><th>实际结果</th></tr></thead><tbody>
          ${rows.map((r, i) => `<tr><td>${i + 1}</td><td>${r.order_id}</td><td>${pct(r.probability)}</td>
            <td>${r.remaining_minutes} 分钟</td><td>${revealed ? (r.outcome === 'late' ? '<b class="late">超时</b>' : r.outcome === 'unknown' ? '未知' : '未超时') : '—'}</td></tr>`).join('')}
          </tbody></table></div></section><p class="c-quota__note">图表来自 2022-08-20 至 2022-09-24 的统一验证集；覆盖率分母为曾进入候选池的 7,218 笔已知超时订单。提醒后的实际改善无法由历史回放推断。</p>`;
      root.querySelector('#c-round').addEventListener('change', event => { roundIndex = Number(event.target.value); revealed = false; render(); });
      root.querySelectorAll('[data-budget]').forEach(button => button.addEventListener('click', () => { budget = Number(button.dataset.budget); revealed = false; render(); }));
      root.querySelector('#c-reveal').addEventListener('click', () => { revealed = !revealed; render(); });
    }
    render();
  };
})();
