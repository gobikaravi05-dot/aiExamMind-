// ExamMind global JS
(function() {
  // Auto-hide toasts
  document.querySelectorAll('.toast').forEach(t => {
    setTimeout(() => t.style.opacity = '0', 4000);
    setTimeout(() => t.remove(), 4500);
  });

  // Confirm dialogs
  document.querySelectorAll('[data-confirm]').forEach(el => {
    el.addEventListener('click', (e) => {
      const msg = el.getAttribute('data-confirm');
      if (!confirm(msg)) e.preventDefault();
    });
  });
})();

// Toast helper
function showToast(msg, type='primary') {
  let wrap = document.querySelector('.toast-wrap');
  if (!wrap) { wrap = document.createElement('div'); wrap.className = 'toast-wrap'; document.body.appendChild(wrap); }
  const t = document.createElement('div');
  t.className = 'toast ' + type;
  t.innerHTML = `<i class="fas fa-info-circle"></i><span>${msg}</span>`;
  wrap.appendChild(t);
  setTimeout(() => t.style.opacity = '0', 3500);
  setTimeout(() => t.remove(), 4000);
}

// Dropzone helper
function initDropzone(zone, input, onFile) {
  zone.addEventListener('click', () => input.click());
  ['dragover'].forEach(ev => zone.addEventListener(ev, e => { e.preventDefault(); zone.classList.add('dragover'); }));
  ['dragleave', 'drop'].forEach(ev => zone.addEventListener(ev, e => { e.preventDefault(); zone.classList.remove('dragover'); }));
  zone.addEventListener('drop', e => {
    e.preventDefault();
    if (e.dataTransfer.files.length) { input.files = e.dataTransfer.files; onFile(input.files[0]); }
  });
  input.addEventListener('change', e => { if (input.files[0]) onFile(input.files[0]); });
}

// CSS Bar chart renderer
function renderBarChart(container, data /* [{label,value,max}] */) {
  container.innerHTML = '';
  const maxVal = Math.max(...data.map(d => d.max || d.value), 1);
  data.forEach(d => {
    const pct = (d.value / maxVal) * 100;
    const bar = document.createElement('div');
    bar.className = 'bar';
    bar.style.height = pct + '%';
    bar.innerHTML = `<span class="value">${d.value}</span><span class="label">${d.label}</span>`;
    container.appendChild(bar);
  });
}

// Pie via conic-gradient
function renderPie(el, legend, segments /* [{label,value,color}] */) {
  const total = segments.reduce((s,x) => s + x.value, 0) || 1;
  let acc = 0;
  const stops = segments.map(s => {
    const start = (acc/total)*360; acc += s.value;
    const end = (acc/total)*360;
    return `${s.color} ${start}deg ${end}deg`;
  }).join(', ');
  el.style.background = `conic-gradient(${stops})`;
  el.style.boxShadow = 'inset 0 0 0 40px white, 0 6px 20px -4px rgba(10,102,255,0.15)';
  legend.innerHTML = segments.map(s => `<li><span class="swatch" style="background:${s.color}"></span>${s.label} <b style="margin-left:auto">${s.value}</b></li>`).join('');
}