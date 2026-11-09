// Dashboard: 今天, 岗位 and 我的申请. Data comes from /api/*; the only writes are the user's own
// actions (我已申请, status, 待确认 sorting, undo), each logged on the server.
// The page language (中文 / EN, D41) is the only thing kept in localStorage.
const TAG = {DS: 't-purple', DE: 't-teal', AI_E: 't-magenta', PM: 't-cyan', DA: 't-blue', ML: 't-green'};
const KIND_TAG = {assessment: 't-purple', interview: 't-teal', request_info: 't-warm', offer: 't-green', suspicious: 't-red',
                  pending: 't-blue', rejection: 't-red', received: 't-gray'};
const PAGE = 100;
const EN_DATE = {weekday: 'long', month: 'long', day: 'numeric'};
const COLUMNS = [['todo', ['preparing', 'needs_answer', 'needs_takeover', 'ready']], ['submitted', ['submitted']],
                 ['assessment', ['assessment']], ['interview', ['interview']], ['offer', ['offer']]];

// ---------------------------------------------------------------- strings
const STR = {
  zh: {
    docTitle: '求职助手', brand1: '求职', brand2: '助手', navAria: '页面', navToday: '今天', navJobs: '岗位', navApps: '我的申请',
    loading: '读取中…', collecting: t => `正在采集岗位（${t} 开始）`, updated: (d, t) => `岗位 ${d} ${t} 已更新`,
    mailChecked: (d, t) => ` · 邮件 ${d} ${t} 已检查`,
    lastFailed: '（上次失败）', neverCollected: '还没有采集过岗位', offline: m => '连不上 agent：' + m,
    dryOn: '演练模式：不会提交', dryOff: '演练模式已关闭',
    todayTitle: (y, m, d, wd) => `${m} 月 ${d} 日，${['', '星期一', '星期二', '星期三', '星期四', '星期五', '星期六', '星期日'][wd]}`,
    newCount: n => `今天有 ${n} 个新岗位`, noNew: '今天还没有新岗位', todoCount: n => `${n} 件事需要你处理，`, sep: '，', listSep: '、',
    authExpired: 'Gmail 授权已过期', authMissing: 'Gmail 还没有连接',
    authExpiredText: t => `从 ${t} 起没能读邮件。重新授权后会从断开的地方接着读，不会漏。`,
    authMissingText: '连接后 agent 才能读招聘邮件、更新申请状态。', authRun: '在终端运行',
    todoTitle: '需要你处理', todoEmpty: '现在没有需要你处理的事。',
    kind: {assessment: '笔试邀请', interview: '面试邀请', request_info: '补材料', offer: 'Offer', suspicious: '可疑邮件', pending: '待确认'},
    openGmail: '在 Gmail 里打开', goSort: '去归类',
    pendingRow: n => `${n} 封求职邮件对不上你的申请记录`, due: d => `${d} 截止`, receivedOn: d => `${d} 收到`,
    suspiciousNote: '已打上“可疑”标签，留在收件箱',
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
    detailAria: '岗位详情', appAria: '申请详情', close: '关闭', openPage: '打开岗位页', openEmail: '打开那封邮件',
    markApplied: '我已申请', inApps: '已在“我的申请”里',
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
    appsSub: (n, total) => total ? `${n} 份进行中。点开卡片看邮件记录、改状态；邮件改的状态判断错了可以撤回` : '还没有申请。在岗位详情里点“我已申请”，或者收到“已收到申请”的邮件后，会出现在这里。',
    pendingTitle: '待确认', pendingHint: '邮件对不上申请记录，或者分不清是哪一条',
    col: {todo: '待申请', submitted: '已申请', assessment: '笔试', interview: '面试', offer: 'Offer'},
    colTodoEmpty: '自动申请上线后（阶段 4），填好等你检查的申请会在这里', none: '暂无',
    byEmail: '邮件', byYou: '你标记的', noReply: n => `${n} 天无回复`, appliedOn: d => `${d} 申请`,
    status: {preparing: '准备中', needs_answer: '等你回答', needs_takeover: '需要接手', ready: '等你检查', submitted: '已申请',
             assessment: '笔试', interview: '面试', offer: 'Offer', rejected: '被拒', dismissed: '放弃'},
    closedSum: (n, r, d) => `已结束 ${n} 个（被拒 ${r}，放弃 ${d}）`,
    closedRejected: (d, mail) => `${d} 被拒` + (mail ? '（邮件）' : ''), closedDismissed: '你放弃的',
    undoJudgement: '撤回判断', restore: '恢复',
    assignTo: '归到哪份申请', newApp: '新建一份申请', confirm: '确定', notJob: '不是求职邮件',
    companyPh: '公司', rolePh: '岗位（可不填）', noCompany: '没认出公司', from: s => `来自 ${s}`,
    statusLabel: '状态', statusByEmail: (d, s) => `${d} 由邮件改为“${s}”。判断错了可以撤回，或者直接在这里选对的状态。`,
    events: '记录', noEvents: '还没有邮件记录。', undoChange: '撤回这次改动',
    labelled: (ls, arch) => `Gmail 已打上“${ls.join('”“')}”标签` + (arch ? '并归档' : ''),
    cat: {received: '已收到申请', rejection: '拒信', assessment: '笔试邀请', interview: '面试邀请', request_info: '补材料',
          offer: 'Offer', suspicious: '可疑邮件', other: '其他'},
    catShort: {received: '已收到', rejection: '拒信', assessment: '笔试', interview: '面试', request_info: '补材料', offer: 'Offer',
               suspicious: '可疑', other: '其他'}, noRole: '岗位未写明',
    evApplied: '你标记为已申请', evSet: s => `你改为“${s}”`, viaEmail: '邮件',
    gmailUndoFailed: '状态已撤回，但 Gmail 里的标签没能撤回（授权可能过期），请在 Gmail 里手动去掉。',
    failed: m => '操作失败：' + m,
    manualApply: '手动申请', markSubmitted: '我已提交，标记为已申请', back: '← 返回岗位信息', manualMeta: '手动申请',
    matTitle: '材料', applyPage: '申请页', applyVia: a => (a ? `${a}，在新标签页打开` : '在新标签页打开'), openApply: '打开申请页',
    resumeT: '简历', resumeOf: l => `推荐 ${l} 简历`, noResume: '这个方向还没有简历', downloadPdf: '下载 PDF',
    clNone: '还没有生成', clGen: '生成', clWriting: '正在写，大约 30 秒…', clOk: '✓ 事实核查通过', clLook: '需要看一眼：',
    clMeta: (w, p, d, v) => ` · ${w} 字 · ${p} 页 · ${d} 生成（第 ${v} 版）`, clRegen: '重新生成',
    folderT: '申请文件夹', folderNone: '还没有。生成 cover letter 或点“打开文件夹”时会建好', openFolder: '打开文件夹',
    answersT: '常用答案', answersHint: '来自知识库，点“复制”后到申请页粘贴。', ansSearch: '搜索知识库里的其他答案',
    grp: {contact: '联系方式', education: '学历', authorization: '工作授权', eeo: 'EEO（自愿填写）', other: '其他'},
    copy: '复制', copied: '已复制', ansNone: '知识库里没有符合的答案。',
    rvAria: '简历的变化', rvDone: '全部处理完', kResume: '简历更新',
    rvRow: (l, n) => `${l} 简历换了：${n} 处和事实总表不一样`,
    rvRowSub: (d, f) => `${d} 发现 profile/resumes/${f} 有变化。确认之前，cover letter 照常用事实总表里现在的内容`,
    goConfirm: '去确认', rvTitle: l => `${l} 简历的变化`, rvMeta: (f, n) => `profile/resumes/${f} · 和事实总表对比 · 还有 ${n} 处`,
    rvIntro: '只有你点“加进事实总表”或“改成新的”，事实总表才会改。改之前会先备份。',
    rvKind: {new: '新内容', changed: '说法变了', missing: '简历里没写'},
    rvNewWhere: '事实总表里没有。加到哪里：', rvNewItem: '新建一个项目…', rvNewName: '项目名称', rvNewStart: '开始年月 YYYY-MM',
    rvAdd: '加进事实总表', rvIgnore: '忽略', rvReplace: '改成新的', rvKeep: '保留原来的', rvKeepFact: '保留', rvDelete: '从事实总表删除',
    rvDeleteItem: n => `删除整个“${n}”`, rvWholeItem: n => `“${n}”整个都不在这份简历里`,
    rvChangedWhere: id => `对应 ${id}`, rvMissingWhere: '事实总表里有、这份简历没写。不同方向的简历本来会挑着写，一般选保留；以后不想再用这条经历就删除（会先备份）。',
    rvStatus: {added: '已加进事实总表', replaced: '已改成新的', kept: '保留', ignored: '已忽略', deleted: '已从事实总表删除'},
    rvMissingFold: n => `${n} 条事实总表里有、这份简历没写：保留还是删除？`,
    navKb: '知识库', kbSub: n => `${n} 条答案，申请表遇到相同的问题会直接用。敏感问题只用你确认过的答案`,
    kbAskTitle: '等你回答', kbAskHint: '自动申请遇到没答案的问题时，也会出现在这里', kbSaved: '已记录的答案',
    kbSearch: '搜索问题或答案', kbNoAsk: '现在没有等你回答的问题。',
    kbFrom: (co, t) => `来自 ${co} · ${t} 的申请表，这份申请停在这一步等你`,
    kbEarlySum: n => `还有 ${n} 个问题没有答案，可以提前填；不填的话申请时遇到再问你`,
    kbSensitiveNote: '敏感问题：以后只会用你填的这个答案，不会让模型猜。', kbEarlyNote: '现在填好，以后申请表遇到就不用再问你。',
    kbYourAnswer: '你的回答', kbScopeAll: '以后都用这个答案', kbScopeCo: co => `只用于 ${co}`,
    kbSaveContinue: '保存并继续申请', kbSave: '保存', kbLater: '申请时再问我', kbCancel: '取消', kbDelete: '删除', kbEdit: '编辑',
    kbSensitive: '敏感', kbCat: {fixed: '固定信息', standard: '通用', company: '公司专用'}, kbUsed: n => `，用过 ${n} 次`,
    kbFilter: {all: '全部', fixed: '固定信息', standard: '通用', company: '公司专用', sensitive: '敏感'},
    kbHQ: '问题', kbHA: '答案', kbHC: '分类', kbNone: '没有符合条件的答案。',
    kbConfirmDelete: q => `确定删除这条答案吗？\n${q}\n删除后申请表遇到这个问题会重新问你。`,
  },
  en: {
    docTitle: 'Job Agent', brand1: 'Job ', brand2: 'Agent', navAria: 'Pages', navToday: 'Today', navJobs: 'Jobs', navApps: 'Applications',
    loading: 'Loading…', collecting: t => `Collecting jobs (started ${t})`, updated: (d, t) => `Jobs ${d} ${t}`,
    mailChecked: (d, t) => ` · mail ${d} ${t}`,
    lastFailed: ' (last run failed)', neverCollected: 'No jobs collected yet', offline: m => 'Cannot reach the agent: ' + m,
    dryOn: 'Dry run: no submissions', dryOff: 'Dry run is off',
    todayTitle: (y, m, d, wd) => new Date(y, m - 1, d).toLocaleDateString('en-US', EN_DATE),
    newCount: n => `${n} new job${n === 1 ? '' : 's'} today`, noNew: 'No new jobs today yet', todoCount: n => `${n} thing${n === 1 ? '' : 's'} need${n === 1 ? 's' : ''} you. `, sep: ', ', listSep: ', ',
    authExpired: 'Gmail authorization expired', authMissing: 'Gmail is not connected yet',
    authExpiredText: t => `Mail has not been read since ${t}. Authorize again and it continues where it stopped; nothing is missed.`,
    authMissingText: 'Connect it so the agent can read hiring emails and update your applications.', authRun: 'Run in a terminal:',
    todoTitle: 'Needs you', todoEmpty: 'Nothing needs you right now.',
    kind: {assessment: 'Assessment', interview: 'Interview', request_info: 'Request', offer: 'Offer', suspicious: 'Suspicious', pending: 'To sort'},
    openGmail: 'Open in Gmail', goSort: 'Sort them',
    pendingRow: n => `${n} job email${n === 1 ? '' : 's'} could not be matched to your applications`, due: d => `due ${d}`, receivedOn: d => `received ${d}`,
    suspiciousNote: 'Labelled "Suspicious" and left in the inbox',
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
    detailAria: 'Job details', appAria: 'Application details', close: 'Close', openPage: 'Open job page', openEmail: 'Open the email',
    markApplied: 'I applied', inApps: 'In Applications',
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
    appsSub: (n, total) => total ? `${n} in progress. Open a card for its emails and status; a status set by email can be undone` : 'No applications yet. Click "I applied" on a job, or they appear when an "application received" email arrives.',
    pendingTitle: 'To sort', pendingHint: 'Emails that match no application, or more than one',
    col: {todo: 'To apply', submitted: 'Applied', assessment: 'Assessment', interview: 'Interview', offer: 'Offer'},
    colTodoEmpty: 'Once auto-apply is live (phase 4), prepared applications waiting for your review appear here', none: 'None',
    byEmail: 'Email', byYou: 'Marked by you', noReply: n => `${n} days, no reply`, appliedOn: d => `applied ${d}`,
    status: {preparing: 'Preparing', needs_answer: 'Needs an answer', needs_takeover: 'Needs you', ready: 'Ready to review', submitted: 'Applied',
             assessment: 'Assessment', interview: 'Interview', offer: 'Offer', rejected: 'Rejected', dismissed: 'Withdrawn'},
    closedSum: (n, r, d) => `Closed: ${n} (rejected ${r}, withdrawn ${d})`,
    closedRejected: (d, mail) => `rejected ${d}` + (mail ? ' (email)' : ''), closedDismissed: 'withdrawn by you',
    undoJudgement: 'Undo', restore: 'Restore',
    assignTo: 'Which application', newApp: 'New application', confirm: 'Confirm', notJob: 'Not a job email',
    companyPh: 'Company', rolePh: 'Role (optional)', noCompany: 'Company not recognised', from: s => `from ${s}`,
    statusLabel: 'Status', statusByEmail: (d, s) => `Set to "${s}" by an email on ${d}. If that is wrong, undo it or pick the right status here.`,
    events: 'History', noEvents: 'No emails yet.', undoChange: 'Undo this change',
    labelled: (ls, arch) => `Gmail label "${ls.join('", "')}"` + (arch ? ', archived' : ''),
    cat: {received: 'Application received', rejection: 'Rejection', assessment: 'Assessment', interview: 'Interview invitation',
          request_info: 'Request for information', offer: 'Offer', suspicious: 'Suspicious', other: 'Other'},
    catShort: {received: 'Received', rejection: 'Rejection', assessment: 'Assessment', interview: 'Interview', request_info: 'Request',
               offer: 'Offer', suspicious: 'Suspicious', other: 'Other'}, noRole: 'Role not named',
    evApplied: 'You marked it as applied', evSet: s => `You set it to "${s}"`, viaEmail: 'email',
    gmailUndoFailed: 'The status is undone, but the Gmail label could not be removed (authorization may have expired). Please remove it in Gmail.',
    failed: m => 'Failed: ' + m,
    manualApply: 'Apply manually', markSubmitted: 'I submitted it: mark as applied', back: '← Back to the job', manualMeta: 'Manual application',
    matTitle: 'Materials', applyPage: 'Application page', applyVia: a => (a ? `${a}, opens in a new tab` : 'Opens in a new tab'), openApply: 'Open application page',
    resumeT: 'Resume', resumeOf: l => `Suggested: ${l} resume`, noResume: 'No resume for this direction yet', downloadPdf: 'Download PDF',
    clNone: 'Not written yet', clGen: 'Write it', clWriting: 'Writing, about 30 seconds…', clOk: '✓ Fact check passed', clLook: 'Please check: ',
    clMeta: (w, p, d, v) => ` · ${w} words · ${p} page${p === 1 ? '' : 's'} · written ${d} (version ${v})`, clRegen: 'Write again',
    folderT: 'Application folder', folderNone: 'Not yet. It is created when you write the cover letter or open the folder', openFolder: 'Open folder',
    answersT: 'Common answers', answersHint: 'From your answers; copy and paste them into the form.', ansSearch: 'Search your other answers',
    grp: {contact: 'Contact', education: 'Education', authorization: 'Work authorization', eeo: 'EEO (voluntary)', other: 'Other'},
    copy: 'Copy', copied: 'Copied', ansNone: 'No saved answer matches.',
    rvAria: 'Resume changes', rvDone: 'Done with the rest', kResume: 'Resume',
    rvRow: (l, n) => `Your ${l} resume changed: ${n} difference${n === 1 ? '' : 's'} from the fact sheet`,
    rvRowSub: (d, f) => `Noticed ${d} that profile/resumes/${f} changed. Until you confirm, cover letters use the fact sheet as it is`,
    goConfirm: 'Review', rvTitle: l => `${l} resume changes`, rvMeta: (f, n) => `profile/resumes/${f} · compared with the fact sheet · ${n} left`,
    rvIntro: 'The fact sheet only changes when you click "Add to fact sheet" or "Use the new one". It is backed up first.',
    rvKind: {new: 'New', changed: 'Changed', missing: 'Not on this resume'},
    rvNewWhere: 'Not in the fact sheet. Add it to:', rvNewItem: 'A new project…', rvNewName: 'Project name', rvNewStart: 'Start YYYY-MM',
    rvAdd: 'Add to fact sheet', rvIgnore: 'Ignore', rvReplace: 'Use the new one', rvKeep: 'Keep the old one', rvKeepFact: 'Keep', rvDelete: 'Delete from fact sheet',
    rvDeleteItem: n => `Delete all of "${n}"`, rvWholeItem: n => `None of "${n}" is on this resume`,
    rvChangedWhere: id => `Fact ${id}`, rvMissingWhere: 'In the fact sheet but not on this resume. Resumes for different roles leave things out, so usually keep it; delete it if you never want to use it again (backed up first).',
    rvStatus: {added: 'Added to the fact sheet', replaced: 'Updated', kept: 'Kept', ignored: 'Ignored', deleted: 'Deleted from the fact sheet'},
    rvMissingFold: n => `${n} fact${n === 1 ? ' is' : 's are'} in the fact sheet but not on this resume: keep or delete?`,
    navKb: 'Answers', kbSub: n => `${n} answers, used whenever a form asks the same question. Sensitive questions only use answers you confirmed`,
    kbAskTitle: 'Waiting for you', kbAskHint: 'Questions an application meets with no answer also appear here', kbSaved: 'Saved answers',
    kbSearch: 'Search questions or answers', kbNoAsk: 'Nothing is waiting for an answer.',
    kbFrom: (co, t) => `From the ${co} · ${t} application, which is waiting at this step`,
    kbEarlySum: n => `${n} more question${n === 1 ? ' has' : 's have'} no answer yet. Answer early, or be asked when an application meets ${n === 1 ? 'it' : 'them'}`,
    kbSensitiveNote: 'Sensitive: only the answer you give here will ever be used; the model never guesses.', kbEarlyNote: 'Answer now and forms will not have to ask you later.',
    kbYourAnswer: 'Your answer', kbScopeAll: 'Use for every application', kbScopeCo: co => `Only for ${co}`,
    kbSaveContinue: 'Save and continue', kbSave: 'Save', kbLater: 'Ask me later', kbCancel: 'Cancel', kbDelete: 'Delete', kbEdit: 'Edit',
    kbSensitive: 'Sensitive', kbCat: {fixed: 'Fixed', standard: 'General', company: 'Company only'}, kbUsed: n => `, used ${n}×`,
    kbFilter: {all: 'All', fixed: 'Fixed', standard: 'General', company: 'Company only', sensitive: 'Sensitive'},
    kbHQ: 'Question', kbHA: 'Answer', kbHC: 'Kind', kbNone: 'No answers match.',
    kbConfirmDelete: q => `Delete this answer?\n${q}\nForms that ask it will ask you again.`,
  },
};
let lang = localStorage.getItem('lang') === 'en' ? 'en' : 'zh';
const S = () => STR[lang];
const tr = r => (r && typeof r === 'object' ? (r[lang] ?? r.zh) : r);   // a {zh, en} text, or an old plain string

let status = {directions: [], preferred_cities: []};
let todayData = null, mailTodo = null, appsData = null, pendingData = null, kbData = null, rvData = null;
let rvOpen = null;
const kbFilt = {kind: 'all', q: ''};
let kbEditing = null;
let allJobs = [];
let lastError = null;
let shown = PAGE;
const filt = {dir: '', type: '', loc: '', q: ''};

const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const label = short => (status.directions.find(d => d.short === short) || {label: short}).label;
async function api(path) { const r = await fetch(path); if (!r.ok) throw new Error(path + ' ' + r.status); return r.json(); }
async function post(path, body) {
  const r = await fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})});
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.detail || r.status);
  return d;
}
const md = iso => (iso ? iso.slice(5, 10).replace('-', '/') : '');
const gmailBtn = url => `<a class="btn" href="${esc(url)}" target="_blank" rel="noopener">${esc(S().openGmail)}</a>`;
const gmailLink = url => `<a class="link small" href="${esc(url)}" target="_blank" rel="noopener">${esc(S().openGmail)}</a>`;

function daysAgo(iso) {
  const d = Math.floor((Date.now() - new Date(iso.slice(0, 10) + 'T12:00:00')) / 864e5);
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
function flash(msg) { alert(msg); }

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
  renderAll(true);
}
document.querySelectorAll('.lang button').forEach(b => b.addEventListener('click', () => setLang(b.dataset.lang)));

// ---------------------------------------------------------------- navigation
function go(id) {
  document.querySelectorAll('section.page').forEach(p => p.classList.toggle('on', p.id === id));
  document.querySelectorAll('nav button').forEach(b => b.dataset.page === id ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current'));
  window.scrollTo(0, 0);
}
document.querySelectorAll('nav button').forEach(b => b.addEventListener('click', () => go(b.dataset.page)));
document.addEventListener('click', e => { const g = e.target.closest('[data-goto]'); if (g) go(g.dataset.goto); });

// ---------------------------------------------------------------- header
function renderStatus() {
  if (lastError) { $('status').textContent = S().offline(lastError); return; }
  const lc = status.last_collect, mc = mailTodo && mailTodo.last_check;
  $('status').textContent = (status.collect_running_since ? S().collecting(status.collect_running_since.slice(11, 16))
    : lc ? S().updated(md(lc.finished_at), lc.finished_at.slice(11, 16)) + (lc.ok ? '' : S().lastFailed)
    : status.dry_run === undefined ? S().loading : S().neverCollected)
    + (mc ? S().mailChecked(md(mc.finished_at), mc.finished_at.slice(11, 16)) + (mc.ok ? '' : S().lastFailed) : '');
  const dry = $('dry');
  dry.textContent = status.dry_run === undefined ? '' : status.dry_run ? S().dryOn : S().dryOff;
  dry.classList.toggle('dry', status.dry_run === false);
}

// ---------------------------------------------------------------- today
function todoRows() {
  if (!mailTodo) return [];
  const s = S(), rows = [];
  for (const it of mailTodo.items) {
    const tag = `<span class="tag ${KIND_TAG[it.kind]}">${esc(s.kind[it.kind])}</span>`;
    if (it.kind === 'suspicious') {
      rows.push(`<div class="row">${tag}<div>“${esc(it.subject)}”<div class="small">${esc(tr(it.summary))} ${esc(s.suspiciousNote)}</div></div>${gmailBtn(it.gmail)}</div>`);
      continue;
    }
    const when = s.receivedOn(md(it.at)) + (it.deadline ? s.sep : '');
    rows.push(`<div class="row">${tag}<div><span class="co">${esc(it.company || '')}</span> ${esc(it.title || '')}`
      + `<div class="small">${esc(tr(it.summary))} ${esc(when)}${it.deadline ? `<b>${esc(s.due(md(it.deadline)))}</b>` : ''}</div></div>${gmailBtn(it.gmail)}</div>`);
  }
  for (const rv of (rvData && rvData.reviews) || []) {
    if (!rv.open) continue;
    rows.push(`<div class="row"><span class="tag t-cyan">${esc(s.kResume)}</span><div>${esc(s.rvRow(rv.label, rv.open))}`
      + `<div class="small">${esc(s.rvRowSub(md(rv.found_at), rv.file))}</div></div><button class="btn primary" data-rv="${esc(rv.file)}">${esc(s.goConfirm)}</button></div>`);
  }
  const p = mailTodo.pending;
  if (p.count) rows.push(`<div class="row"><span class="tag ${KIND_TAG.pending}">${esc(s.kind.pending)}</span><div>${esc(s.pendingRow(p.count))}`
    + `<div class="small">${esc(p.companies.filter(Boolean).join(s.listSep))}</div></div><button class="btn primary" data-goto="apps">${esc(s.goSort)}</button></div>`);
  return rows;
}
function renderToday() {
  const t = todayData;
  if (!t) return;
  const s = S();
  const [y, m, d] = t.date.split('-').map(Number);
  $('todayTitle').textContent = s.todayTitle(y, m, d, t.weekday);
  const rows = todoRows();
  $('todaySub').textContent = (rows.length ? s.todoCount(rows.length) : '') + (t.new_count ? s.newCount(t.new_count) : s.noNew);
  $('todoList').innerHTML = rows.length ? rows.join('') : `<div class="empty-row">${esc(s.todoEmpty)}</div>`;
  const auth = mailTodo && mailTodo.gmail_auth;
  const bad = auth && auth.state !== 'ok';
  $('authBanner').hidden = !bad;
  if (bad) {
    $('authTitle').textContent = auth.state === 'expired' ? s.authExpired : s.authMissing;
    $('authText').textContent = auth.state === 'expired' ? s.authExpiredText(md(auth.at) + ' ' + auth.at.slice(11, 16)) : s.authMissingText;
  }
  $('newList').innerHTML = t.new_top.length ? t.new_top.map(j => jobRow(j, true)).join('')
    : `<div class="empty-row">${esc(t.baseline_today ? s.baselineToday : s.noNewYet)}</div>`;
  const st = t.stats;
  $('stats').innerHTML = [[st.applied, s.applied], [st.waiting, s.waiting], [st.interview, s.interview], [st.rejected, s.rejected]]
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

// ---------------------------------------------------------------- job detail panel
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
let jobView = 'info', manualData = null, manualQ = '';
function renderDetail() {
  const j = openJobData;
  if (!j) return;
  const s = S();
  $('dCo').textContent = j.company;
  $('dTitle').textContent = j.title;
  $('dFootInfo').hidden = jobView !== 'info';
  $('dFootManual').hidden = jobView !== 'manual';
  const btn = $('dApplied');
  btn.disabled = !!j.application;
  btn.textContent = j.application ? s.inApps : s.markSubmitted;
  $('dLink').href = j.url;
  if (jobView === 'manual') { renderManual(); return; }
  const r = j.reasons || {};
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
}
function ansRow(a) {
  const tag = a.sensitive ? `<span class="tag t-red sm">${esc(S().kbSensitive)}</span>` : '';
  return `<div class="row ansrow"><div class="small">${tag}${esc(a.question)}</div><span class="a">${esc(a.answer)}</span>`
    + `<button class="link" data-copy="${esc(a.answer)}">${esc(S().copy)}</button></div>`;
}
function renderManual() {
  const m = manualData, s = S(), j = openJobData;
  $('dMeta').textContent = s.manualMeta;
  if (!m) { $('dBody').innerHTML = `<p class="small">${esc(s.loading)}</p>`; return; }
  const base = `/api/jobs/${encodeURIComponent(j.id)}/file/`;
  const cl = m.cover_letter;
  let clLine, clBtns;
  if (m.writing) { clLine = esc(s.clWriting); clBtns = ''; }
  else if (!cl) { clLine = esc(s.clNone); clBtns = `<button class="btn primary" data-clgen>${esc(s.clGen)}</button>`; }
  else {
    const status = cl.problems.length ? `<span class="errc">${esc(s.clLook)}${esc(cl.problems.join('; '))}</span>` : `<span class="okc">${esc(s.clOk)}</span>`;
    clLine = status + esc(s.clMeta(cl.words, cl.pages, md(cl.created), cl.version));
    clBtns = `<a class="btn" href="${base}cover_letter.pdf" target="_blank" rel="noopener">PDF</a>`
      + (cl.docx ? `<a class="btn" href="${base}cover_letter.docx">Word</a>` : '') + `<button class="link" data-clgen>${esc(s.clRegen)}</button>`;
  }
  const resume = m.resume.available
    ? `<a class="btn" href="${base}resume.pdf" target="_blank" rel="noopener">${esc(s.downloadPdf)}</a>` : '';
  let h = `<button class="link back" data-back>${esc(s.back)}</button><h4>${esc(s.matTitle)}</h4><div class="list mat">`
    + `<div class="row"><div><b>${esc(s.applyPage)}</b><div class="small">${esc(s.applyVia(m.ats))}</div></div><a class="btn primary" href="${esc(m.apply_url)}" target="_blank" rel="noopener">${esc(s.openApply)}</a></div>`
    + `<div class="row"><div><b>${esc(s.resumeT)}</b><div class="small">${esc(m.resume.label ? s.resumeOf(m.resume.label) : s.noResume)}</div></div>${resume}</div>`
    + `<div class="row"><div><b>Cover letter</b><div class="small">${clLine}</div></div><div class="btns">${clBtns}</div></div>`
    + `<div class="row"><div><b>${esc(s.folderT)}</b><div class="small">${esc(m.folder || s.folderNone)}</div></div><button class="btn" data-openfolder>${esc(s.openFolder)}</button></div></div>`;
  h += `<h4>${esc(s.answersT)}</h4><p class="small" style="margin:0">${esc(s.answersHint)}</p>`
    + `<input class="kbs" type="text" id="ansQ" placeholder="${esc(s.ansSearch)}" value="${esc(manualQ)}"><div id="ansList"></div>`;
  $('dBody').innerHTML = h;
  renderAnswers();
}
function renderAnswers() {
  const box = $('ansList');
  if (!box || !manualData) return;
  const s = S(), q = manualQ.trim().toLowerCase(), g = manualData.answers;
  if (q) {
    const hits = Object.values(g).flat().filter(a => (a.question + ' ' + a.answer).toLowerCase().includes(q));
    box.innerHTML = hits.length ? `<div class="list">${hits.map(ansRow).join('')}</div>` : `<p class="small">${esc(s.ansNone)}</p>`;
    return;
  }
  box.innerHTML = ['contact', 'education', 'authorization', 'eeo'].filter(k => g[k].length)
    .map(k => `<p class="grp">${esc(s.grp[k])}</p><div class="list">${g[k].map(ansRow).join('')}</div>`).join('');
}
async function loadManual() {
  manualData = await api(`/api/jobs/${encodeURIComponent(openJobData.id)}/manual`);
  if (jobView === 'manual') renderManual();
}
async function openJob(id) {
  openJobData = await api('/api/jobs/' + encodeURIComponent(id));
  jobView = 'info'; manualData = null; manualQ = '';
  renderDetail();
  $('dBody').scrollTop = 0;
  wrap.classList.add('open');
}
$('dManual').addEventListener('click', async () => {
  jobView = 'manual';
  renderDetail();
  $('dBody').scrollTop = 0;
  try { await loadManual(); } catch (err) { flash(S().failed(err.message)); }
});
$('dBody').addEventListener('input', e => { if (e.target.id === 'ansQ') { manualQ = e.target.value; renderAnswers(); } });
$('dBody').addEventListener('click', async e => {
  const s = S();
  if (e.target.closest('[data-back]')) { jobView = 'info'; renderDetail(); $('dBody').scrollTop = 0; return; }
  const c = e.target.closest('[data-copy]');
  if (c) {
    try { await navigator.clipboard.writeText(c.dataset.copy); c.textContent = s.copied; setTimeout(() => { c.textContent = S().copy; }, 1500); }
    catch (err) { flash(s.failed(err.message)); }
    return;
  }
  try {
    if (e.target.closest('[data-openfolder]')) { await post(`/api/jobs/${encodeURIComponent(openJobData.id)}/open-folder`); await loadManual(); }
    if (e.target.closest('[data-clgen]')) {
      const id = openJobData.id;
      const writing = post(`/api/jobs/${encodeURIComponent(id)}/cover-letter`);
      manualData.writing = true; renderManual();
      try { await writing; } finally { if (openJobData && openJobData.id === id) await loadManual(); }
    }
  } catch (err) { flash(s.failed(err.message)); }
});
$('dApplied').addEventListener('click', async () => {
  if (!openJobData || openJobData.application) return;
  try {
    await post(`/api/jobs/${encodeURIComponent(openJobData.id)}/applied`);
    openJobData.application = {status: 'submitted'};
    renderDetail();
    refresh(true);
  } catch (err) { flash(S().failed(err.message)); }
});

// ---------------------------------------------------------------- 我的申请
function cardHtml(a) {
  const s = S();
  const lines = [];
  if (a.status === 'submitted') {
    lines.push((a.by_email ? `<span class="tag t-blue sm">${esc(s.byEmail)}</span>` : esc(s.byYou) + ' · ') + esc(s.appliedOn(md(a.submitted_at))));
    const days = Math.floor((Date.now() - new Date(a.last_event_at || a.submitted_at)) / 864e5);
    if (days >= 14) lines.push(`<span class="when">${esc(s.noReply(days))}</span>`);
  } else {
    lines.push((a.by_email ? `<span class="tag t-blue sm">${esc(s.byEmail)}</span>` : '') + esc(tr(a.summary) || s.status[a.status]));
    if (a.deadline) lines.push(`<span class="when"><b>${esc(s.due(md(a.deadline)))}</b></span>`);
  }
  return `<div class="card${a.by_email ? ' mail' : ''}" data-app="${esc(a.id)}"><div class="co">${esc(a.company)}</div>`
    + `<div class="t">${esc(a.title || s.noRole)}</div><div class="small">${lines.join('')}</div></div>`;
}
function pendingHtml(e) {
  const s = S();
  const opts = e.choices.map(c => `<option value="${esc(c.id)}">${esc(c.company)} ${esc(c.title || S().noRole)}</option>`).join('');
  const first = e.same_company === 1 ? '' : `<option value="" selected>${esc(s.assignTo)}…</option>`;
  const who = e.company ? `<span class="co">${esc(e.company)}</span>` : `<span class="small">${esc(s.noCompany)}</span>`;
  return `<div class="row" data-mail="${esc(e.gmail_id)}"><span class="tag ${KIND_TAG[e.category] || 't-gray'}">${esc(s.catShort[e.category] || '?')}</span>`
    + `<div>${who} · ${esc(md(e.at))}<div class="small">${esc(tr(e.summary) || e.subject)} ${esc(s.from(e.sender))}</div>${gmailLink(e.gmail)}</div>`
    + `<div class="newfields"><select aria-label="${esc(s.assignTo)}">${first}${opts}<option value="new">${esc(s.newApp)}…</option></select>`
    + `<input class="nf" hidden placeholder="${esc(s.companyPh)}" value="${esc(e.company || '')}"><input class="nf" hidden placeholder="${esc(s.rolePh)}" value="${esc(e.role || '')}"></div>`
    + `<div class="acts"><button class="btn primary" data-act="assign">${esc(s.confirm)}</button><button class="btn" data-act="notjob">${esc(s.notJob)}</button></div></div>`;
}
function renderApps() {
  if (!appsData) return;
  const s = S();
  const act = appsData.active;
  $('appsSub').textContent = s.appsSub(act.length, act.length + appsData.closed.length);
  const pend = (pendingData && pendingData.emails) || [];
  $('pendingBlock').hidden = !pend.length;
  $('pendingCount').textContent = pend.length || '';
  $('pendingList').innerHTML = pend.map(pendingHtml).join('');
  $('board').innerHTML = COLUMNS.map(([key, sts]) => {
    const cards = act.filter(a => sts.includes(a.status));
    const empty = key === 'todo' ? s.colTodoEmpty : s.none;
    return `<div class="col"><h3>${esc(s.col[key])} <span class="small">${cards.length}</span></h3>`
      + (cards.length ? cards.map(cardHtml).join('') : `<div class="empty">${esc(empty)}</div>`) + '</div>';
  }).join('');
  const closed = appsData.closed;
  $('closedBox').hidden = !closed.length;
  const rej = closed.filter(a => a.status === 'rejected').length;
  $('closedSum').textContent = s.closedSum(closed.length, rej, closed.length - rej);
  $('closedList').innerHTML = closed.map(a => {
    const what = a.status === 'rejected' ? s.closedRejected(md(a.last_event_at), a.by_email) : s.closedDismissed;
    const btn = a.undo ? `<button class="link" data-undo="${esc(a.id)}">${esc(s.undoJudgement)}</button>`
      : a.status === 'dismissed' ? `<button class="link" data-restore="${esc(a.id)}">${esc(s.restore)}</button>` : '<span></span>';
    return `<div class="row"><span><span class="co">${esc(a.company)}</span> ${esc(a.title || s.noRole)}</span><span class="small">${esc(what)}</span>`
      + `${a.gmail ? gmailLink(a.gmail) : '<span></span>'}${btn}</div>`;
  }).join('');
}
$('pendingList').addEventListener('change', e => {
  if (e.target.tagName !== 'SELECT') return;
  e.target.dataset.touched = '1';
  e.target.closest('.row').querySelectorAll('.nf').forEach(i => { i.hidden = e.target.value !== 'new'; });
});
$('pendingList').addEventListener('click', async e => {
  const b = e.target.closest('[data-act]');
  if (!b) return;
  const row = b.closest('[data-mail]'), id = encodeURIComponent(row.dataset.mail);
  try {
    if (b.dataset.act === 'notjob') await post(`/api/emails/${id}/not-job`);
    else {
      const v = row.querySelector('select').value;
      if (!v) return;
      const [company, role] = [...row.querySelectorAll('.nf')].map(i => i.value);
      await post(`/api/emails/${id}/assign`, v === 'new' ? {company, role} : {application_id: v});
    }
    refresh(true);
  } catch (err) { flash(S().failed(err.message)); }
});
async function undoApp(id) {
  const r = await post(`/api/apps/${encodeURIComponent(id)}/undo`);
  if (r.gmail_error) flash(S().gmailUndoFailed);
}
document.addEventListener('click', async e => {
  const u = e.target.closest('[data-undo]'), rs = e.target.closest('[data-restore]');
  try {
    if (u) {
      await undoApp(u.dataset.undo);
      await refresh(true);
      if (awrap.classList.contains('open') && openApp) await openAppPanel(openApp.id);
    }
    if (rs) { await post(`/api/apps/${encodeURIComponent(rs.dataset.restore)}/status`, {status: 'submitted'}); refresh(true); }
  } catch (err) { flash(S().failed(err.message)); }
});

// ---------------------------------------------------------------- application detail panel
const awrap = $('appWrap');
let openApp = null;
function renderAppDetail() {
  const a = openApp;
  if (!a) return;
  const s = S();
  $('aCo').textContent = a.company;
  $('aTitle').textContent = a.title || s.noRole;
  $('aMeta').textContent = [shortLoc(a.location), a.job_type === 'intern' ? s.intern : a.job_type ? s.fullTime : '', s.appliedOn(md(a.submitted_at))]
    .filter(Boolean).join(' · ');
  const userSts = ['submitted', 'assessment', 'interview', 'offer', 'rejected', 'dismissed'];
  const opts = (userSts.includes(a.status) ? '' : `<option value="" selected disabled>${esc(s.status[a.status] || a.status)}</option>`)
    + userSts.map(v => `<option value="${v}"${v === a.status ? ' selected' : ''}>${esc(s.status[v])}</option>`).join('');
  let h = `<h4>${esc(s.statusLabel)}</h4><select id="aStatus">${opts}</select>`;
  if (a.can_undo) h += `<p class="small" style="margin:6px 0 0">${esc(s.statusByEmail(md(a.last_event_at), s.status[a.status]))}</p>`;
  h += `<h4>${esc(s.events)}</h4>`;
  if (!a.events.length) h += `<p class="small" style="margin:0">${esc(s.noEvents)}</p>`;
  else h += '<ul class="timeline">' + a.events.map(ev => {
    if (ev.kind === 'user') return `<li><b>${esc(md(ev.at))} ${esc(ev.action === 'applied' ? s.evApplied : s.evSet(s.status[ev.to] || ev.to))}</b></li>`;
    const meta = [s.viaEmail, ev.labels.length ? s.labelled(ev.labels, ev.archived) : ''].filter(Boolean).join(s.sep);
    return `<li class="mail"><b>${esc(md(ev.at))} ${esc(s.cat[ev.category] || '')}</b> <span class="small">· ${esc(meta)}</span>`
      + `<div class="small">${esc(tr(ev.summary))}${ev.deadline ? ' ' + esc(s.due(md(ev.deadline))) : ''}</div>`
      + `<div class="acts">${gmailLink(ev.gmail)}${ev.undo ? `<button class="link small" data-undo="${esc(a.id)}">${esc(s.undoChange)}</button>` : ''}</div></li>`;
  }).join('') + '</ul>';
  $('aBody').innerHTML = h;
  $('aStatus').addEventListener('change', async e => {
    try { await post(`/api/apps/${encodeURIComponent(a.id)}/status`, {status: e.target.value}); await openAppPanel(a.id); refresh(true); }
    catch (err) { flash(S().failed(err.message)); }
  });
  const link = $('aLink');
  link.hidden = !a.url;
  link.href = a.url || '#';
  link.textContent = a.manual ? s.openEmail : s.openPage;
}
async function openAppPanel(id) {
  openApp = await api('/api/apps/' + encodeURIComponent(id));
  renderAppDetail();
  awrap.classList.add('open');
}

// ---------------------------------------------------------------- 知识库
function askHtml(p, fromApp) {
  const s = S();
  const tag = p.sensitive ? `<span class="tag t-red sm">${esc(s.kbSensitive)}</span>` : '';
  const note = fromApp ? s.kbFrom(p.company || '', p.title || '') : (p.sensitive ? s.kbSensitiveNote : s.kbEarlyNote);
  const scope = fromApp && p.company ? `<select data-scope><option value="all">${esc(s.kbScopeAll)}</option><option value="company">${esc(s.kbScopeCo(p.company))}</option></select>` : '';
  const btns = fromApp ? `<button class="btn primary" data-kb-answer>${esc(s.kbSaveContinue)}</button>`
    : `<button class="btn primary" data-kb-answer>${esc(s.kbSave)}</button><button class="btn" data-kb-later>${esc(s.kbLater)}</button>`;
  return `<div class="ask" data-pending="${p.id}"><p class="q">${tag}${esc(p.question)}</p><p class="from small">${esc(note)}</p>`
    + `<div class="ctl"><input type="text" placeholder="${esc(s.kbYourAnswer)}">${scope}${btns}</div></div>`;
}
function kbRowHtml(e) {
  const s = S();
  const cat = s.kbCat[e.category] + (e.company ? `: ${e.company}` : '') + (e.use_count ? s.kbUsed(e.use_count) : '');
  const tag = e.sensitive ? `<span class="tag t-red sm">${esc(s.kbSensitive)}</span>` : '';
  if (kbEditing === e.id) {
    return `<div class="row editing" data-kb="${e.id}"><span>${tag}${esc(e.question)}</span><input type="text" value="${esc(e.answer)}">`
      + `<span class="small">${esc(cat)}</span><span class="acts"><button class="btn primary" data-kb-save>${esc(s.kbSave)}</button>`
      + `<button class="btn" data-kb-cancel>${esc(s.kbCancel)}</button><button class="link danger" data-kb-delete>${esc(s.kbDelete)}</button></span></div>`;
  }
  return `<div class="row" data-kb="${e.id}"><span>${tag}${esc(e.question)}</span><span>${esc(e.answer)}</span>`
    + `<span class="small">${esc(cat)}</span><button class="link" data-kb-edit>${esc(s.kbEdit)}</button></div>`;
}
function renderKb() {
  if (!kbData) return;
  const s = S(), es = kbData.entries;
  $('kbSub').textContent = s.kbSub(es.length);
  const apps = kbData.from_applications, early = kbData.early;
  $('kbAskCount').textContent = apps.length || '';
  $('kbFromApps').innerHTML = apps.length ? apps.map(p => askHtml(p, true)).join('') : `<div class="empty-row list">${esc(s.kbNoAsk)}</div>`;
  $('kbEarlyBox').hidden = !early.length;
  $('kbEarlySum').textContent = s.kbEarlySum(early.length);
  $('kbEarly').innerHTML = early.map(p => askHtml(p, false)).join('');
  const counts = {all: es.length, fixed: 0, standard: 0, company: 0, sensitive: 0};
  es.forEach(e => { counts[e.category]++; if (e.sensitive) counts.sensitive++; });
  $('kbSeg').innerHTML = Object.keys(counts).map(k => `<button data-kind="${k}" class="${k === kbFilt.kind ? 'on' : ''}">${esc(s.kbFilter[k])} ${counts[k]}</button>`).join('');
  const q = kbFilt.q.trim().toLowerCase();
  const list = es.filter(e => (kbFilt.kind === 'all' || (kbFilt.kind === 'sensitive' ? e.sensitive : e.category === kbFilt.kind))
    && (!q || (e.question + ' ' + e.answer + ' ' + (e.company || '')).toLowerCase().includes(q)));
  const hdr = `<div class="row hdr"><span>${esc(s.kbHQ)}</span><span>${esc(s.kbHA)}</span><span>${esc(s.kbHC)}</span><span></span></div>`;
  $('kbList').innerHTML = hdr + (list.length ? list.map(kbRowHtml).join('') : `<div class="empty-row">${esc(s.kbNone)}</div>`);
}
async function reloadKb() { kbData = await api('/api/kb'); renderKb(); }
$('kbSeg').addEventListener('click', e => { const b = e.target.closest('[data-kind]'); if (b) { kbFilt.kind = b.dataset.kind; renderKb(); } });
$('kbQ').addEventListener('input', e => { kbFilt.q = e.target.value; renderKb(); });
document.getElementById('kb').addEventListener('click', async e => {
  const s = S();
  try {
    const row = e.target.closest('[data-kb]');
    if (e.target.closest('[data-kb-edit]')) { kbEditing = Number(row.dataset.kb); renderKb(); row && document.querySelector(`[data-kb="${kbEditing}"] input`)?.focus(); return; }
    if (e.target.closest('[data-kb-cancel]')) { kbEditing = null; renderKb(); return; }
    if (e.target.closest('[data-kb-save]')) {
      await post(`/api/kb/${row.dataset.kb}`, {answer: row.querySelector('input').value});
      kbEditing = null; await reloadKb(); return;
    }
    if (e.target.closest('[data-kb-delete]')) {
      const entry = kbData.entries.find(x => x.id === Number(row.dataset.kb));
      if (!confirm(s.kbConfirmDelete(entry ? entry.question : ''))) return;
      await post(`/api/kb/${row.dataset.kb}/delete`);
      kbEditing = null; await reloadKb(); return;
    }
    const card = e.target.closest('[data-pending]');
    if (card && e.target.closest('[data-kb-answer]')) {
      const answer = card.querySelector('input').value;
      if (!answer.trim()) { card.querySelector('input').focus(); return; }
      const sc = card.querySelector('[data-scope]');
      await post(`/api/kb/pending/${card.dataset.pending}/answer`, {answer, scope: sc ? sc.value : 'all'});
      await reloadKb(); return;
    }
    if (card && e.target.closest('[data-kb-later]')) { await post(`/api/kb/pending/${card.dataset.pending}/later`); await reloadKb(); }
  } catch (err) { flash(s.failed(err.message)); }
});

// ---------------------------------------------------------------- 换简历提醒 (D49)
function rvItemHtml(it) {
  const s = S(), cls = it.kind === 'missing' ? 'diff missing' : 'diff';
  const tag = `<span class="tag ${it.kind === 'new' ? 't-green' : it.kind === 'changed' ? 't-warm' : 't-gray'} sm">${esc(s.rvKind[it.kind])}</span>`;
  const closed = it.status !== 'open';
  let body = '', btns = '';
  if (it.kind === 'new') {
    body = `<p class="t">${esc(it.text)}</p>`;
    const opts = rvData.fact_items.map(x => `<option value="${esc(x.id)}"${x.id === it.suggested_item ? ' selected' : ''}>${esc(x.name)}${x.title ? ' · ' + esc(x.title) : ''}</option>`).join('');
    btns = `<select data-rv-target><option value=""${it.suggested_item ? '' : ' selected'}>${esc(s.rvNewItem)}</option>${opts}</select>`
      + `<input data-rv-name placeholder="${esc(s.rvNewName)}" value="${esc(it.suggested_name || '')}"${it.suggested_item ? ' hidden' : ''}>`
      + `<input data-rv-start placeholder="${esc(s.rvNewStart)}"${it.suggested_item ? ' hidden' : ''}>`
      + `<button class="btn primary" data-rv-act="add">${esc(s.rvAdd)}</button><button class="btn" data-rv-act="ignore">${esc(s.rvIgnore)}</button>`;
    body += `<p class="where">${esc(s.rvNewWhere)}</p>`;
  } else if (it.kind === 'changed') {
    body = `<p class="t old">${esc(it.old_text || '')}</p><p class="t">${esc(it.text)}</p><p class="where">${esc(s.rvChangedWhere(it.fact_id))}</p>`;
    btns = `<button class="btn primary" data-rv-act="replace">${esc(s.rvReplace)}</button><button class="btn" data-rv-act="keep">${esc(s.rvKeep)}</button>`;
  } else {
    body = `<p class="t">${esc(it.old_text || '')}</p><p class="where">${esc(s.rvMissingWhere)}</p>`;
    btns = `<button class="btn primary" data-rv-act="keep">${esc(s.rvKeepFact)}</button><button class="btn" data-rv-act="delete">${esc(s.rvDelete)}</button>`;
  }
  if (closed) btns = `<span class="okc small">${esc(s.rvStatus[it.status] || it.status)}</span>`;
  return `<div class="${cls}${closed ? ' closed' : ''}" data-rv-n="${it.n}"><p class="k">${tag}</p>${body}<div class="btns">${btns}</div></div>`;
}
function renderReview() {
  const s = S();
  const rv = rvData && rvData.reviews.find(x => x.file === rvOpen);
  if (!rv) { $('rvWrap').classList.remove('open'); return; }
  const open = rv.items.filter(i => i.status === 'open').length;
  $('rvTitle').textContent = s.rvTitle(rv.label);
  $('rvMeta').textContent = s.rvMeta(rv.file, open);
  const main = rv.items.filter(i => i.kind !== 'missing'), missing = rv.items.filter(i => i.kind === 'missing');
  // missing facts grouped by their job / project; when all of an item's facts are missing it can go in one step
  const groups = {};
  missing.forEach(i => { const id = (i.fact_id || '').split('.')[0]; (groups[id] = groups[id] || []).push(i); });
  const missHtml = Object.entries(groups).map(([id, its]) => {
    const info = rvData.fact_items.find(x => x.id === id) || {name: id, facts: 0};
    const whole = info.facts > 0 && its.length >= info.facts && its.some(i => i.status === 'open');
    const head = whole ? `<div class="diff missing" data-rv-n="${its[0].n}"><p class="t"><b>${esc(s.rvWholeItem(info.name))}</b></p>`
      + `<div class="btns"><button class="btn" data-rv-act="delete_item">${esc(s.rvDeleteItem(info.name))}</button></div></div>` : `<p class="grp">${esc(info.name)}</p>`;
    return head + its.map(rvItemHtml).join('');
  }).join('');
  const openMissing = missing.filter(i => i.status === 'open').length;
  $('rvBody').innerHTML = `<p class="small" style="margin:0 0 16px">${esc(s.rvIntro)}</p>` + main.map(rvItemHtml).join('')
    + (missing.length ? `<details class="closed"${openMissing && !main.some(i => i.status === 'open') ? ' open' : ''}><summary>${esc(s.rvMissingFold(missing.length))}</summary><div style="padding:8px">${missHtml}</div></details>` : '');
}
async function reloadReviews() { rvData = await api('/api/resume-reviews'); if (rvOpen) renderReview(); }
document.addEventListener('click', e => {
  const b = e.target.closest('[data-rv]');
  if (b) { rvOpen = b.dataset.rv; renderReview(); $('rvWrap').classList.add('open'); }
});
$('rvBody').addEventListener('change', e => {
  if (!e.target.matches('[data-rv-target]')) return;
  const box = e.target.closest('.diff');
  box.querySelectorAll('[data-rv-name],[data-rv-start]').forEach(i => { i.hidden = !!e.target.value; });
});
$('rvBody').addEventListener('click', async e => {
  const b = e.target.closest('[data-rv-act]');
  if (!b) return;
  const box = b.closest('[data-rv-n]'), body = {action: b.dataset.rvAct};
  if (body.action === 'add') {
    body.item_id = box.querySelector('[data-rv-target]').value || null;
    if (!body.item_id) { body.new_name = box.querySelector('[data-rv-name]').value; body.new_start = box.querySelector('[data-rv-start]').value; }
  }
  try {
    await post(`/api/resume-reviews/${encodeURIComponent(rvOpen)}/items/${box.dataset.rvN}`, body);
    await reloadReviews();
    renderToday();
  } catch (err) { flash(S().failed(err.message)); }
});
$('rvDone').addEventListener('click', async () => {
  try { await post(`/api/resume-reviews/${encodeURIComponent(rvOpen)}/done`); await reloadReviews(); renderToday(); $('rvWrap').classList.remove('open'); }
  catch (err) { flash(S().failed(err.message)); }
});

// ---------------------------------------------------------------- panels
document.addEventListener('click', e => {
  const row = e.target.closest('.row.click[data-id]');
  if (row) openJob(row.dataset.id);
  const card = e.target.closest('.card[data-app]');
  if (card) openAppPanel(card.dataset.app);
});
const closeAll = () => document.querySelectorAll('.dw').forEach(w => w.classList.remove('open'));
document.querySelectorAll('[data-close]').forEach(el => el.addEventListener('click', closeAll));
document.addEventListener('keydown', e => { if (e.key === 'Escape') closeAll(); });

// ---------------------------------------------------------------- load + refresh every 2 minutes
function renderAll(force) {
  renderStatus();
  renderToday();
  buildFilters();
  render();
  // do not redraw a part of the page the user is typing or choosing in
  const busy = id => { const el = $(id); return el.contains(document.activeElement)
    || [...el.querySelectorAll('input')].some(i => i.value && !i.defaultValue) || [...el.querySelectorAll('select')].some(x => x.dataset.touched); };
  if (force || !busy('pendingList')) renderApps();
  if (force || (kbEditing === null && !busy('kb'))) renderKb();
  if (wrap.classList.contains('open')) renderDetail();
  if (awrap.classList.contains('open')) renderAppDetail();
  if ($('rvWrap').classList.contains('open') && (force || !busy('rvBody'))) renderReview();
}
async function refresh(force) {
  try {
    status = await api('/api/status');
    [todayData, allJobs, mailTodo, appsData, pendingData, kbData, rvData] = await Promise.all([
      api('/api/today'), api('/api/jobs').then(r => r.jobs), api('/api/mail-todo'), api('/api/apps'), api('/api/pending'), api('/api/kb'),
      api('/api/resume-reviews')]);
    allJobs.sort((a, b) => b.score - a.score || (b.new - a.new));     // new jobs first among equal scores
    lastError = null;
  } catch (err) {
    lastError = err.message;
  }
  renderAll(force);
}
applyStatic();
renderStatus();
refresh(true);
setInterval(() => refresh(false), 120000);
