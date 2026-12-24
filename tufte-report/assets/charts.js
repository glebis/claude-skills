/* Draws the Chart.js figures that render.py describes in #report-charts. */
(function () {
  const specs = JSON.parse(document.getElementById('report-charts').textContent);
  if (!window.Chart) {
    // Library unavailable: show the data tables in place of empty boxes.
    specs.forEach(s => {
      const fig = document.getElementById(s.id).closest('figure');
      fig.querySelector('.canvas-box').hidden = true;
      fig.querySelector('.chart-data').open = true;
    });
    return;
  }
  // Canvas cannot read CSS variables, so resolve them to real colours here.
  const css = getComputedStyle(document.documentElement);
  const color = c => c.startsWith('--') ? css.getPropertyValue(c).trim() : c;
  const alpha = (hex, a) => hex + Math.round(a * 255).toString(16).padStart(2, '0');
  const serif = css.getPropertyValue('--serif');
  Chart.defaults.font.family = serif;
  Chart.defaults.font.size = 14;
  Chart.defaults.color = color('--ink-light');
  Chart.defaults.scale.grid.color = color('--rule');
  Chart.defaults.animation = false;
  Chart.defaults.maintainAspectRatio = false;

  // Names each line at its last point, moving labels apart when they collide.
  const endLabels = {
    id: 'endLabels',
    afterDatasetsDraw(chart, _, o) {
      if (!o.on) return;
      const items = [];
      chart.data.datasets.forEach((d, i) => {
        const pts = chart.getDatasetMeta(i).data;
        for (let k = pts.length - 1; k >= 0; k--) {
          if (!pts[k].skip) { items.push({ text: d.label, x: pts[k].x, y: pts[k].y }); break; }
        }
      });
      items.sort((a, b) => a.y - b.y);
      const top = chart.chartArea.top + 6, bottom = chart.chartArea.bottom;
      items.forEach((it, i) => { it.y = Math.max(it.y, i ? items[i - 1].y + 16 : top); });
      for (let i = items.length - 1; i >= 0; i--) {
        items[i].y = Math.min(items[i].y, i === items.length - 1 ? bottom : items[i + 1].y - 16);
      }
      const c = chart.ctx;
      c.save();
      c.font = '14px ' + serif;
      c.fillStyle = color('--ink');
      c.textBaseline = 'middle';
      items.forEach(it => c.fillText(it.text, chart.chartArea.right + 8, it.y));
      c.restore();
    }
  };

  function draw(s) {
    const allLines = s.datasets.every(d => d.kind === 'line');
    const dated = s.dated && allLines;
    const xs = s.labels.map(l => dated ? Date.parse(l + 'T00:00:00Z') : l);
    const day = ms => new Date(ms).toLocaleDateString(document.documentElement.lang,
      { day: 'numeric', month: 'short', year: '2-digit', timeZone: 'UTC' });
    const direct = allLines && s.datasets.length > 1;
    const measure = document.createElement('canvas').getContext('2d');
    measure.font = '14px ' + serif;
    const pad = direct ? 12 + Math.max(...s.datasets.map(d => measure.measureText(d.label).width)) : 8;

    const datasets = s.datasets.map(d => {
      const c = color(d.color);
      const points = d.pointColors && d.pointColors.map(color);
      return {
        type: d.kind, label: d.label, yAxisID: d.right ? 'y1' : 'y',
        data: dated ? d.values.map((v, i) => ({ x: xs[i], y: v })) : d.values,
        borderColor: c, borderWidth: d.kind === 'line' ? 2 : 0, borderDash: d.dash || [],
        backgroundColor: d.kind === 'line' ? alpha(c, 0.12) : alpha(c, 0.75),
        fill: d.fill ? 'origin' : false, tension: 0, spanGaps: false, clip: 8,
        pointRadius: d.dash ? 0 : (s.labels.length > 40 && !points ? 0 : 3),
        // A lone reading between two gaps has no line, so it always needs a dot.
        ...(s.labels.length > 40 && !points && !d.dash ? {
          pointRadius: k => {
            const v = d.values, i = k.dataIndex;
            return v[i] != null && v[i - 1] == null && v[i + 1] == null ? 3 : 0;
          }
        } : {}),
        pointHitRadius: 10, pointBackgroundColor: points || c, pointBorderColor: points || c,
        order: d.kind === 'line' ? 0 : 1
      };
    });
    const hasBar = s.datasets.some(d => d.kind === 'bar');
    const scales = {
      x: { stacked: !!s.stacked, grid: { display: false }, ticks: { maxTicksLimit: 8, maxRotation: 0 } },
      y: { stacked: !!s.stacked, beginAtZero: hasBar || s.zero, title: { display: true, text: s.yLabel } }
    };
    if (dated) {
      Object.assign(scales.x, { type: 'linear', offset: false, min: xs[0], max: xs[xs.length - 1] });
      scales.x.afterBuildTicks = axis => {
        const n = Math.max(2, Math.min(xs.length, Math.floor(axis.width / 90)));
        const step = Math.ceil((xs.length - 1) / (n - 1));
        axis.ticks = xs.filter((_, i) => i % step === 0).map(value => ({ value }));
      };
      scales.x.ticks = { callback: v => day(v), maxRotation: 0, autoSkip: false };
    }
    if (s.datasets.some(d => d.right)) {
      scales.y1 = { position: 'right', grid: { display: false }, title: { display: true, text: s.y2Label } };
    }
    new Chart(document.getElementById(s.id), {
      type: 'bar', data: { labels: xs, datasets },
      plugins: [endLabels],
      options: {
        layout: { padding: { right: pad } }, scales,
        interaction: { mode: 'index', intersect: false },
        plugins: {
          endLabels: { on: direct },
          legend: { display: !direct && s.datasets.length > 1, align: 'end', labels: { boxWidth: 10, boxHeight: 10 } },
          tooltip: { callbacks: dated ? { title: i => day(i[0].parsed.x) } : {} }
        }
      }
    });
  }
  const ready = document.fonts ? document.fonts.ready : Promise.resolve();
  ready.then(() => specs.forEach(draw));
})();
