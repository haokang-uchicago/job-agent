// Phase 1 dashboard: 今天 and 岗位, read-only. Data comes from /api/*; nothing is kept in localStorage.
const TAG = {DS: 't-purple', DE: 't-teal', AI_E: 't-magenta', PM: 't-cyan', DA: 't-blue', ML: 't-green'};
const WEEK = ['', '星期一', '星期二', '星期三', '星期四', '星期五', '星期六', '星期日'];
const PAGE = 100;
const UNIT = {hour: '小时', week: '周', month: '月', year: '年'};
let status = {directions: [], preferred_cities: []};
let allJobs = [];
let shown = PAGE;
const filt = {dir: '', type: '', loc: '', q: ''};

const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const label = short => (status.directions.find(d => d.short === short) || {label: short}).label;
async function api(path) { const r = await fetch(path); if (!r.ok) throw new Error(path + ' ' + r.status); return r.json(); }

function daysAgo(iso) {
  const d = Math.floor((Date.now() - new Date(iso + 'T12:00:00')) / 864e5);
  return d <= 0 ? '今天' : d === 1 ? '昨天' : `${d} 天前`;
}
function shortLoc(loc) {
  const parts = loc.split(';').map(s => s.trim()).filter(s => s && !/^(united states( of america)?|usa?|u\.s\.)$/i.test(s));
  if (!parts.length) return '未写地点';
  return parts.length > 2 ? `${parts[0]} 等 ${parts.length} 处` : parts.join(' / ');
}
function sponsorCell(j) {
  return j.skip ? `<span class="small" style="color:var(--err)">${esc(j.sponsor)}</span>` : `<span class="small">${esc(j.sponsor)}</span>`;
}
function jobRow(j, withButton) {
  const last = withButton ? '<button class="btn">查看</button>' : `<span class="small">${j.new ? '今天新出现' : daysAgo(j.posted)}</span>`;
  return `<div class="row click" data-id="${esc(j.id)}"><span class="co">${esc(j.company)}</span><span>${esc(j.title)}</span>`
    + `<span class="tag ${TAG[j.direction] || ''}">${esc(label(j.direction))}</span><span class="small">${esc(shortLoc(j.location))}</span>`
    + `<span class="score">${Math.round(j.score)}</span>${sponsorCell(j)}${last}</div>`;
}

// ---------------------------------------------------------------- navigation
function go(id) {
  document.querySelectorAll('section.page').forEach(p => p.classList.toggle('on', p.id === id));
  document.querySelectorAll('nav button').forEach(b => b.dataset.page === id ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current'));
  window.scrollTo(0, 0);
}
document.querySelectorAll('nav button').forEach(b => b.addEventListener('click', () => go(b.dataset.page)));
document.querySelectorAll('[data-goto]').forEach(b => b.addEventListener('click', () => go(b.dataset.goto)));

// ---------------------------------------------------------------- header
async function loadStatus() {
  status = await api('/api/status');
  const t = status.collect_running_since ? `正在采集岗位（${status.collect_running_since.slice(11, 16)} 开始）`
    : status.last_collect ? `岗位 ${status.last_collect.finished_at.slice(5, 10).replace('-', '/')} ${status.last_collect.finished_at.slice(11, 16)} 已更新${status.last_collect.ok ? '' : '（上次失败）'}`
    : '还没有采集过岗位';
  $('status').textContent = t;
  const dry = $('dry');
  dry.textContent = status.dry_run ? '演练模式：不会提交' : '演练模式已关闭';
  dry.classList.toggle('dry', !status.dry_run);
}

// ---------------------------------------------------------------- today
async function loadToday() {
  const t = await api('/api/today');
  const [y, m, d] = t.date.split('-').map(Number);
  $('todayTitle').textContent = `${m} 月 ${d} 日，${WEEK[t.weekday]}`;
  $('todaySub').textContent = t.new_count ? `今天有 ${t.new_count} 个新岗位` : '今天还没有新岗位';
  $('newList').innerHTML = t.new_top.length ? t.new_top.map(j => jobRow(j, true)).join('')
    : `<div class="empty-row">${t.baseline_today ? '今天的第一次采集是基准，之后新出现的岗位会显示在这里。' : '今天还没有新出现的岗位。'}</div>`;
  const s = t.stats;
  $('stats').innerHTML = [[s.applied, '已申请'], [s.waiting, '等待回复'], [s.interview, '面试中'], [s.rejected, '被拒']]
    .map(([n, l]) => `<div class="tile"><b>${n}</b><span>${l}</span></div>`).join('');
}

// ---------------------------------------------------------------- jobs
function buildFilters() {
  $('dirSeg').innerHTML = [['', '全部'], ...status.directions.map(d => [d.short, d.label])]
    .map(([v, l]) => `<button data-v="${esc(v)}" class="${v === filt.dir ? 'on' : ''}">${esc(l)}</button>`).join('');
  $('dirSeg').querySelectorAll('button').forEach(b => b.addEventListener('click', () => { filt.dir = b.dataset.v; buildFilters(); render(); }));
  const sel = $('locSel');
  if (sel.options.length === 1) {
    for (const c of status.preferred_cities) sel.add(new Option(c === 'Chicago' ? '芝加哥' : c, 'preferred'));
    sel.add(new Option('远程', 'remote'));
    sel.add(new Option('其他地点', 'other'));
  }
}
function render() {
  const q = filt.q.trim().toLowerCase();
  const list = allJobs.filter(j => (!filt.dir || j.direction === filt.dir) && (!filt.type || j.job_type === filt.type)
    && (!filt.loc || j.loc_tier === filt.loc) && (!q || (j.company + ' ' + j.title).toLowerCase().includes(q)));
  $('jobsSub').textContent = `${list.length} 个符合条件、仍在招的岗位` + (list.length !== allJobs.length ? `（共 ${allJobs.length} 个）` : '');
  const hdr = '<div class="row hdr"><span>公司</span><span>职位</span><span>方向</span><span>地点</span><span>分数</span><span>担保</span><span>发布</span></div>';
  $('jobList').innerHTML = hdr + (list.length ? list.slice(0, shown).map(j => jobRow(j, false)).join('') : '<div class="empty-row">没有符合条件的岗位。</div>');
  $('moreBtn').hidden = list.length <= shown;
  $('moreBtn').textContent = `显示更多（还有 ${list.length - shown} 个）`;
}
async function loadJobs() {
  allJobs = (await api('/api/jobs')).jobs;
  allJobs.sort((a, b) => b.score - a.score || (b.new - a.new));     // new jobs first among equal scores
  buildFilters();
  render();
}
$('typeSel').addEventListener('change', e => { filt.type = e.target.value; shown = PAGE; render(); });
$('locSel').addEventListener('change', e => { filt.loc = e.target.value; shown = PAGE; render(); });
$('q').addEventListener('input', e => { filt.q = e.target.value; shown = PAGE; render(); });
$('moreBtn').addEventListener('click', () => { shown += PAGE; render(); });

// ---------------------------------------------------------------- detail panel
const wrap = $('drawerWrap');
function sponsorText(j) {
  const h = j.h1b;
  const hist = !h ? 'H-1B 记录还没查到。'
    : h.filings ? `H-1B 记录：近两年给类似职位办过 ${h.filings} 份（公司全部 ${h.total} 份）。`
    : h.total ? `H-1B 记录：近两年办过 ${h.total} 份，但没有类似职位。` : 'H-1B 记录：近两年没查到（公司法定名称可能不同）。';
  const flag = {offers: 'JD 写明提供签证担保。', explicitly_no: 'JD 写明不提供担保。', citizenship_required: 'JD 要求美国公民或安全许可。'}[j.sponsorship_flag] || 'JD 没有写明。';
  return flag + hist;
}
function payText(p) {
  if (!p) return 'JD 没有写薪资。';
  const f = v => '$' + (v >= 1000 ? Math.round(v).toLocaleString('en-US') : v);
  const range = p.min && p.max && p.min !== p.max ? `${f(p.min)}–${f(p.max)}` : f(p.min || p.max);
  return `${range} / ${UNIT[p.unit] || p.unit}（JD 标明）`;
}
async function openJob(id) {
  const j = await api('/api/jobs/' + encodeURIComponent(id));
  const r = j.reasons || {};
  $('dCo').textContent = j.company;
  $('dTitle').textContent = j.title;
  $('dMeta').textContent = `${shortLoc(j.location)}，${j.job_type === 'intern' ? '实习' : '全职'}，${daysAgo(j.posted)}发布，分数 ${Math.round(j.score)}`;
  const li = a => a.map(x => `<li>${esc(x)}</li>`).join('');
  let h = '';
  if (r.skip) h += `<p class="small" style="margin:0 0 16px;color:var(--err)">${esc((r.cons || [])[0] || '')}</p>`;
  if ((r.pros || []).length) h += `<h4>为什么推荐</h4><ul>${li(r.pros)}</ul>`;
  const cons = (r.cons || []).slice(r.skip ? 1 : 0);
  if (cons.length) h += `<h4>需要注意</h4><ul class="cons">${li(cons)}</ul>`;
  h += `<h4>担保情况</h4><p class="small" style="margin:0">${esc(sponsorText(j))}</p>`;
  h += `<h4>薪资</h4><p class="small" style="margin:0">${esc(payText(j.pay))}</p>`;
  if (j.resume) h += `<h4>推荐简历</h4><p class="small" style="margin:0">${esc(j.resume.label)} 简历。JD 提到 ${(r.skills || []).length}/${j.resume.skills_total} 项核心技能${(r.skills || []).length ? '：' + esc(r.skills.join('、')) : ''}。</p>`;
  if (j.jd_text) h += `<h4>JD</h4><p class="jd" id="jd">${esc(j.jd_text)}</p><button class="link" id="jdMore" style="margin-top:6px">展开完整 JD</button>`;
  else h += '<h4>JD</h4><p class="small" style="margin:0">没有抓到 JD 文字，请打开岗位页查看。</p>';
  $('dBody').innerHTML = h;
  $('dBody').scrollTop = 0;
  const more = $('jdMore');
  if (more) more.addEventListener('click', () => { const full = $('jd').classList.toggle('full'); more.textContent = full ? '收起 JD' : '展开完整 JD'; });
  $('dLink').href = j.url;
  wrap.classList.add('open');
}
document.addEventListener('click', e => {
  const row = e.target.closest('.row.click[data-id]');
  if (row) openJob(row.dataset.id);
});
document.querySelectorAll('[data-close]').forEach(el => el.addEventListener('click', () => wrap.classList.remove('open')));
document.addEventListener('keydown', e => { if (e.key === 'Escape') wrap.classList.remove('open'); });

// ---------------------------------------------------------------- load + refresh every 2 minutes
async function refresh() {
  try {
    await loadStatus();
    await Promise.all([loadToday(), loadJobs()]);
  } catch (err) {
    $('status').textContent = '连不上 agent：' + err.message;
  }
}
refresh();
setInterval(refresh, 120000);
