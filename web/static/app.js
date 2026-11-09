// Phase 1 dashboard: 今天 and 岗位, read-only. Data comes from /api/*.
// The page language (中文 / EN, D41) is the only thing kept in localStorage.
const TAG = {DS: 't-purple', DE: 't-teal', AI_E: 't-magenta', PM: 't-cyan', DA: 't-blue', ML: 't-green'};
const PAGE = 100;
const EN_DATE = {weekday: 'long', month: 'long', day: 'numeric'};

// ---------------------------------------------------------------- strings
const STR = {
  zh: {
    docTitle: '求职助手', brand1: '求职', brand2: '助手', navAria: '页面', navToday: '今天', navJobs: '岗位',
    loading: '读取中…', collecting: t => `正在采集岗位（${t} 开始）`, updated: (d, t) => `岗位 ${d} ${t} 已更新`,
    lastFailed: '（上次失败）', neverCollected: '还没有采集过岗位', offline: m => '连不上 agent：' + m,
    dryOn: '演练模式：不会提交', dryOff: '演练模式已关闭',
    todayTitle: (y, m, d, wd) => `${m} 月 ${d} 日，${['', '星期一', '星期二', '星期三', '星期四', '星期五', '星期六', '星期日'][wd]}`,
    newCount: n => `今天有 ${n} 个新岗位`, noNew: '今天还没有新岗位',
    todoTitle: '需要你处理', todoEmpty: '现在没有需要你处理的事。自动申请上线后，等你检查的申请会出现在这里。',
    newTitle: '今天新出现的岗位', seeAll: '查看全部岗位',
    baselineToday: '今天的第一次采集是基准，之后新出现的岗位会显示在这里。', noNewYet: '今天还没有新出现的岗位。',
    applied: '已申请', waiting: '等待回复', interview: '面试中', rejected: '被拒',
    view: '查看', newToday: '今天新出现', today: '今天', yesterday: '昨天', daysAgo: n => `${n} 天前`,
    noLoc: '未写地点', moreLocs: (first, n) => `${first} 等 ${n} 处`,
    fDir: '方向', fType: '类型', fLoc: '地点', all: '全部', typeAll: '实习 + 全职', intern: '实习', fullTime: '全职',
    locAll: '所有地点', remote: '远程', otherLoc: '其他地点', city: c => (c === 'Chicago' ? '芝加哥' : c), search: '搜索公司或职位',
    jobsSub: (n, total) => `${n} 个符合条件、仍在招的岗位` + (n !== total ? `（共 ${total} 个）` : ''),
    hCo: '公司', hTitle: '职位', hDir: '方向', hLoc: '地点', hScore: '分数', hSponsor: '担保', hPosted: '发布',
    noMatch: '没有符合条件的岗位。', more: n => `显示更多（还有 ${n} 个）`,
    sponsor: {offers: '明确提供', citizenship_required: '只招公民', explicitly_no: '写明不担保', unknown: '未知',
              h1b_similar: '有记录', h1b_other_roles: '其他职位有记录', h1b_none: '无记录'},
    detailAria: '岗位详情', close: '关闭', openPage: '打开岗位页',
    meta: (loc, type, posted, score) => `${loc}，${type}，${posted}发布，分数 ${score}`,
    whyGood: '为什么推荐', watchOut: '需要注意', sponsorship: '担保情况', pay: '薪资', resume: '推荐简历',
    h1bNone: 'H-1B 记录还没查到。',
    h1bSimilar: (f, t) => `H-1B 记录：近两年给类似职位办过 ${f} 份（公司全部 ${t} 份）。`,
    h1bOther: t => `H-1B 记录：近两年办过 ${t} 份，但没有类似职位。`,
    h1bZero: 'H-1B 记录：近两年没查到（公司法定名称可能不同）。',
    flag: {offers: 'JD 写明提供签证担保。', explicitly_no: 'JD 写明不提供担保。', citizenship_required: 'JD 要求美国公民或安全许可。'},
    flagNone: 'JD 没有写明。',
    noPay: 'JD 没有写薪资。', payLine: (range, unit) => `${range} / ${unit}（JD 标明）`,
    unit: {hour: '小时', week: '周', month: '月', year: '年'},
    resumeLine: (label, n, total, skills) => `${label} 简历。JD 提到 ${n}/${total} 项核心技能${n ? '：' + skills.join('、') : ''}。`,
    jdMore: '展开完整 JD', jdLess: '收起 JD', noJd: '没有抓到 JD 文字，请打开岗位页查看。',
  },
  en: {
    docTitle: 'Job Agent', brand1: 'Job ', brand2: 'Agent', navAria: 'Pages', navToday: 'Today', navJobs: 'Jobs',
    loading: 'Loading…', collecting: t => `Collecting jobs (started ${t})`, updated: (d, t) => `Jobs updated ${d} ${t}`,
    lastFailed: ' (last run failed)', neverCollected: 'No jobs collected yet', offline: m => 'Cannot reach the agent: ' + m,
    dryOn: 'Dry run: nothing is submitted', dryOff: 'Dry run is off',
    todayTitle: (y, m, d, wd) => new Date(y, m - 1, d).toLocaleDateString('en-US', EN_DATE),
    newCount: n => `${n} new job${n === 1 ? '' : 's'} today`, noNew: 'No new jobs today yet',
    todoTitle: 'Needs you', todoEmpty: 'Nothing needs you right now. Once auto-apply is live, applications waiting for your review show up here.',
    newTitle: 'New today', seeAll: 'See all jobs',
    baselineToday: "Today's first collection is the baseline; jobs that appear after it show up here.", noNewYet: 'No new jobs have appeared today yet.',
    applied: 'Applied', waiting: 'Waiting', interview: 'Interviewing', rejected: 'Rejected',
    view: 'View', newToday: 'New today', today: 'Today', yesterday: 'Yesterday', daysAgo: n => `${n} days ago`,
    noLoc: 'No location', moreLocs: (first, n) => `${first} + ${n - 1} more`,
    fDir: 'Direction', fType: 'Type', fLoc: 'Location', all: 'All', typeAll: 'Intern + full-time', intern: 'Intern', fullTime: 'Full-time',
    locAll: 'All locations', remote: 'Remote', otherLoc: 'Other locations', city: c => c, search: 'Search company or title',
    jobsSub: (n, total) => `${n} matching open job${n === 1 ? '' : 's'}` + (n !== total ? ` (of ${total})` : ''),
    hCo: 'Company', hTitle: 'Title', hDir: 'Direction', hLoc: 'Location', hScore: 'Score', hSponsor: 'Sponsorship', hPosted: 'Posted',
    noMatch: 'No jobs match.', more: n => `Show more (${n} left)`,
    sponsor: {offers: 'Sponsors', citizenship_required: 'Citizens only', explicitly_no: 'No sponsorship', unknown: 'Unknown',
              h1b_similar: 'Has record', h1b_other_roles: 'Other roles only', h1b_none: 'No record'},
    detailAria: 'Job details', close: 'Close', openPage: 'Open job page',
    meta: (loc, type, posted, score) => `${loc} · ${type} · posted ${posted.toLowerCase()} · score ${score}`,
    whyGood: 'Why it fits', watchOut: 'Watch out', sponsorship: 'Sponsorship', pay: 'Pay', resume: 'Suggested resume',
    h1bNone: 'H-1B records not looked up yet.',
    h1bSimilar: (f, t) => `H-1B records: ${f} filings for similar roles in the last two years (${t} in total).`,
    h1bOther: t => `H-1B records: ${t} filings in the last two years, but none for similar roles.`,
    h1bZero: 'H-1B records: none found for the last two years (the legal name may differ).',
    flag: {offers: 'The JD says it sponsors visas. ', explicitly_no: 'The JD says no visa sponsorship. ', citizenship_required: 'The JD requires U.S. citizenship or a security clearance. '},
    flagNone: 'The JD does not say. ',
    noPay: 'The JD does not list pay.', payLine: (range, unit) => `${range} / ${unit} (from the JD)`,
    unit: {hour: 'hour', week: 'week', month: 'month', year: 'year'},
    resumeLine: (label, n, total, skills) => `${label} resume. The JD mentions ${n}/${total} core skills${n ? ': ' + skills.join(', ') : ''}.`,
    jdMore: 'Show full JD', jdLess: 'Collapse JD', noJd: 'No JD text was captured; open the job page to read it.',
  },
};
let lang = localStorage.getItem('lang') === 'en' ? 'en' : 'zh';
const S = () => STR[lang];
const tr = r => (r && typeof r === 'object' ? (r[lang] ?? r.zh) : r);   // a {zh, en} reason, or an old plain string

let status = {directions: [], preferred_cities: []};
let todayData = null;
let allJobs = [];
let lastError = null;
let shown = PAGE;
const filt = {dir: '', type: '', loc: '', q: ''};

const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const label = short => (status.directions.find(d => d.short === short) || {label: short}).label;
async function api(path) { const r = await fetch(path); if (!r.ok) throw new Error(path + ' ' + r.status); return r.json(); }

function daysAgo(iso) {
  const d = Math.floor((Date.now() - new Date(iso + 'T12:00:00')) / 864e5);
  return d <= 0 ? S().today : d === 1 ? S().yesterday : S().daysAgo(d);
}
function shortLoc(loc) {
  const parts = loc.split(';').map(s => s.trim()).filter(s => s && !/^(united states( of america)?|usa?|u\.s\.)$/i.test(s));
  if (!parts.length) return S().noLoc;
  return parts.length > 2 ? S().moreLocs(parts[0], parts.length) : parts.join(' / ');
}
function sponsorCell(j) {
  const text = esc(S().sponsor[j.sponsor] || j.sponsor);
  return j.skip ? `<span class="small" style="color:var(--err)">${text}</span>` : `<span class="small">${text}</span>`;
}
function jobRow(j, withButton) {
  const last = withButton ? `<button class="btn">${esc(S().view)}</button>` : `<span class="small">${j.new ? S().newToday : daysAgo(j.posted)}</span>`;
  return `<div class="row click" data-id="${esc(j.id)}"><span class="co">${esc(j.company)}</span><span>${esc(j.title)}</span>`
    + `<span class="tag ${TAG[j.direction] || ''}">${esc(label(j.direction))}</span><span class="small">${esc(shortLoc(j.location))}</span>`
    + `<span class="score">${Math.round(j.score)}</span>${sponsorCell(j)}${last}</div>`;
}

// ---------------------------------------------------------------- language
function applyStatic() {
  document.documentElement.lang = lang === 'en' ? 'en' : 'zh-CN';
  document.querySelectorAll('[data-i18n]').forEach(el => { el.textContent = S()[el.dataset.i18n]; });
  document.querySelectorAll('[data-i18n-ph]').forEach(el => { el.placeholder = S()[el.dataset.i18nPh]; });
  document.querySelectorAll('[data-i18n-aria]').forEach(el => el.setAttribute('aria-label', S()[el.dataset.i18nAria]));
  document.querySelectorAll('.lang button').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.lang === lang)));
}
function setLang(l) {
  lang = l;
  localStorage.setItem('lang', l);
  applyStatic();
  renderAll();
}
document.querySelectorAll('.lang button').forEach(b => b.addEventListener('click', () => setLang(b.dataset.lang)));

// ---------------------------------------------------------------- navigation
function go(id) {
  document.querySelectorAll('section.page').forEach(p => p.classList.toggle('on', p.id === id));
  document.querySelectorAll('nav button').forEach(b => b.dataset.page === id ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current'));
  window.scrollTo(0, 0);
}
document.querySelectorAll('nav button').forEach(b => b.addEventListener('click', () => go(b.dataset.page)));
document.querySelectorAll('[data-goto]').forEach(b => b.addEventListener('click', () => go(b.dataset.goto)));

// ---------------------------------------------------------------- header
function renderStatus() {
  if (lastError) { $('status').textContent = S().offline(lastError); return; }
  const lc = status.last_collect;
  $('status').textContent = status.collect_running_since ? S().collecting(status.collect_running_since.slice(11, 16))
    : lc ? S().updated(lc.finished_at.slice(5, 10).replace('-', '/'), lc.finished_at.slice(11, 16)) + (lc.ok ? '' : S().lastFailed)
    : status.dry_run === undefined ? S().loading : S().neverCollected;
  const dry = $('dry');
  dry.textContent = status.dry_run === undefined ? '' : status.dry_run ? S().dryOn : S().dryOff;
  dry.classList.toggle('dry', status.dry_run === false);
}

// ---------------------------------------------------------------- today
function renderToday() {
  const t = todayData;
  if (!t) return;
  const [y, m, d] = t.date.split('-').map(Number);
  $('todayTitle').textContent = S().todayTitle(y, m, d, t.weekday);
  $('todaySub').textContent = t.new_count ? S().newCount(t.new_count) : S().noNew;
  $('newList').innerHTML = t.new_top.length ? t.new_top.map(j => jobRow(j, true)).join('')
    : `<div class="empty-row">${esc(t.baseline_today ? S().baselineToday : S().noNewYet)}</div>`;
  const s = t.stats;
  $('stats').innerHTML = [[s.applied, S().applied], [s.waiting, S().waiting], [s.interview, S().interview], [s.rejected, S().rejected]]
    .map(([n, l]) => `<div class="tile"><b>${n}</b><span>${esc(l)}</span></div>`).join('');
}

// ---------------------------------------------------------------- jobs
function buildFilters() {
  $('dirSeg').innerHTML = [['', S().all], ...status.directions.map(d => [d.short, d.label])]
    .map(([v, l]) => `<button data-v="${esc(v)}" class="${v === filt.dir ? 'on' : ''}">${esc(l)}</button>`).join('');
  $('dirSeg').querySelectorAll('button').forEach(b => b.addEventListener('click', () => { filt.dir = b.dataset.v; buildFilters(); render(); }));
  const sel = $('locSel');
  sel.innerHTML = '';
  sel.add(new Option(S().locAll, ''));
  for (const c of status.preferred_cities) sel.add(new Option(S().city(c), 'preferred'));
  sel.add(new Option(S().remote, 'remote'));
  sel.add(new Option(S().otherLoc, 'other'));
  sel.value = filt.loc;
}
function render() {
  const q = filt.q.trim().toLowerCase();
  const list = allJobs.filter(j => (!filt.dir || j.direction === filt.dir) && (!filt.type || j.job_type === filt.type)
    && (!filt.loc || j.loc_tier === filt.loc) && (!q || (j.company + ' ' + j.title).toLowerCase().includes(q)));
  $('jobsSub').textContent = S().jobsSub(list.length, allJobs.length);
  const s = S();
  const hdr = `<div class="row hdr">${[s.hCo, s.hTitle, s.hDir, s.hLoc, s.hScore, s.hSponsor, s.hPosted].map(h => `<span>${esc(h)}</span>`).join('')}</div>`;
  $('jobList').innerHTML = hdr + (list.length ? list.slice(0, shown).map(j => jobRow(j, false)).join('') : `<div class="empty-row">${esc(s.noMatch)}</div>`);
  $('moreBtn').hidden = list.length <= shown;
  $('moreBtn').textContent = s.more(list.length - shown);
}
$('typeSel').addEventListener('change', e => { filt.type = e.target.value; shown = PAGE; render(); });
$('locSel').addEventListener('change', e => { filt.loc = e.target.value; shown = PAGE; render(); });
$('q').addEventListener('input', e => { filt.q = e.target.value; shown = PAGE; render(); });
$('moreBtn').addEventListener('click', () => { shown += PAGE; render(); });

// ---------------------------------------------------------------- detail panel
const wrap = $('drawerWrap');
let openJobData = null;
function sponsorText(j) {
  const h = j.h1b, s = S();
  const hist = !h ? s.h1bNone : h.filings ? s.h1bSimilar(h.filings, h.total) : h.total ? s.h1bOther(h.total) : s.h1bZero;
  return (s.flag[j.sponsorship_flag] || s.flagNone) + hist;
}
function payText(p) {
  if (!p) return S().noPay;
  const f = v => '$' + (v >= 1000 ? Math.round(v).toLocaleString('en-US') : v);
  const range = p.min && p.max && p.min !== p.max ? `${f(p.min)}–${f(p.max)}` : f(p.min || p.max);
  return S().payLine(range, S().unit[p.unit] || p.unit);
}
function renderDetail() {
  const j = openJobData;
  if (!j) return;
  const r = j.reasons || {}, s = S();
  $('dCo').textContent = j.company;
  $('dTitle').textContent = j.title;
  $('dMeta').textContent = s.meta(shortLoc(j.location), j.job_type === 'intern' ? s.intern : s.fullTime, daysAgo(j.posted), Math.round(j.score));
  const li = a => a.map(x => `<li>${esc(tr(x))}</li>`).join('');
  let h = '';
  if (r.skip) h += `<p class="small" style="margin:0 0 16px;color:var(--err)">${esc(tr((r.cons || [])[0]) || '')}</p>`;
  if ((r.pros || []).length) h += `<h4>${esc(s.whyGood)}</h4><ul>${li(r.pros)}</ul>`;
  const cons = (r.cons || []).slice(r.skip ? 1 : 0);
  if (cons.length) h += `<h4>${esc(s.watchOut)}</h4><ul class="cons">${li(cons)}</ul>`;
  h += `<h4>${esc(s.sponsorship)}</h4><p class="small" style="margin:0">${esc(sponsorText(j))}</p>`;
  h += `<h4>${esc(s.pay)}</h4><p class="small" style="margin:0">${esc(payText(j.pay))}</p>`;
  if (j.resume) h += `<h4>${esc(s.resume)}</h4><p class="small" style="margin:0">${esc(s.resumeLine(j.resume.label, (r.skills || []).length, j.resume.skills_total, r.skills || []))}</p>`;
  if (j.jd_text) h += `<h4>JD</h4><p class="jd" id="jd">${esc(j.jd_text)}</p><button class="link" id="jdMore" style="margin-top:6px">${esc(s.jdMore)}</button>`;
  else h += `<h4>JD</h4><p class="small" style="margin:0">${esc(s.noJd)}</p>`;
  $('dBody').innerHTML = h;
  const more = $('jdMore');
  if (more) more.addEventListener('click', () => { const full = $('jd').classList.toggle('full'); more.textContent = full ? S().jdLess : S().jdMore; });
  $('dLink').href = j.url;
}
async function openJob(id) {
  openJobData = await api('/api/jobs/' + encodeURIComponent(id));
  renderDetail();
  $('dBody').scrollTop = 0;
  wrap.classList.add('open');
}
document.addEventListener('click', e => {
  const row = e.target.closest('.row.click[data-id]');
  if (row) openJob(row.dataset.id);
});
document.querySelectorAll('[data-close]').forEach(el => el.addEventListener('click', () => wrap.classList.remove('open')));
document.addEventListener('keydown', e => { if (e.key === 'Escape') wrap.classList.remove('open'); });

// ---------------------------------------------------------------- load + refresh every 2 minutes
function renderAll() {
  renderStatus();
  renderToday();
  buildFilters();
  render();
  if (wrap.classList.contains('open')) renderDetail();
}
async function refresh() {
  try {
    status = await api('/api/status');
    [todayData, allJobs] = await Promise.all([api('/api/today'), api('/api/jobs').then(r => r.jobs)]);
    allJobs.sort((a, b) => b.score - a.score || (b.new - a.new));     // new jobs first among equal scores
    lastError = null;
  } catch (err) {
    lastError = err.message;
  }
  renderAll();
}
applyStatic();
renderStatus();
refresh();
setInterval(refresh, 120000);
