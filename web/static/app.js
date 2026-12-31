// Dashboard: 今天, 岗位 (with 自动申请 and 手动申请 in the job panel), 我的申请 and 知识库. Data comes from
// /api/*; the only writes are the user's own actions (我已申请, status, 待确认 sorting, undo, answers,
// start / retry an auto application, pause / resume / quit the agent), each logged on the server.
// The page language (中文 / EN, D41) is the only thing kept in localStorage.
const TAG = {DS: 't-purple', DE: 't-teal', AI_E: 't-magenta', PM: 't-cyan', DA: 't-blue', ML: 't-green'};
const KIND_TAG = {assessment: 't-purple', interview: 't-teal', request_info: 't-warm', offer: 't-green', suspicious: 't-red',
                  pending: 't-blue', rejection: 't-red', received: 't-gray'};
const PAGE = 100;
const EN_DATE = {weekday: 'long', month: 'long', day: 'numeric'};
const COLUMNS = [['todo', ['preparing', 'needs_answer', 'needs_takeover']], ['filled', ['ready']], ['submitted', ['submitted']],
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
    collectTitle: '今天的采集', wantedTitle: '你要的新岗位', collectDaily: t => `每天 ${t} 自动采集`,
    seeAllNew: n => (n ? `查看全部岗位（今天新增 ${n} 个）` : '查看全部岗位'),
    cState: {done: '✓ 已采集', running: '正在采集…', not_started: '还没开始', missed: '今天没有采集', failed: '采集出错'},
    cDoneSub: (a, b) => `${a} 开始 · ${b} 完成`, cRunningSub: a => `${a} 开始，采完自动统计`,
    cNotStartedSub: t => `今天 ${t} 开始（电脑要开着）`, cMissedSub: t => `${t} 时电脑没开或在睡眠；开着 agent 会补跑`,
    cFailedSub: (b, e) => `${b} 停止${e ? ' · ' + e : ''}`,
    tNew: '新岗位', tNewSub: '所有方向，已去掉重复', tWanted: '你要的岗位', tFilled: '已自动填好，等你批准',
    tLater: '采集完再统计', wantedRule: (dirs, min) => [dirs, min != null ? `${min} 分以上` : ''].filter(Boolean).join(' · '),
    fBusy: n => `${n} 个在等服务器`, fManual: n => `${n} 个需手动申请`, fOther: n => `${n} 个在排队或处理中`,
    lStep: {lists: 'GitHub 岗位清单', boards: '公司招聘页', workday: 'Workday 招聘网站', enrich: '补全岗位信息', h1b: '查 H-1B 记录', score: '打分'},
    lTodo: {lists: '', boards: 'Greenhouse / Lever / Ashby', workday: '', enrich: 'JD、薪资、是否还开着', h1b: '公司以前办没办过', score: '算出“你要的岗位”'},
    lUnit: {workday: '家', enrich: '个岗位', h1b: '家公司'}, lNow: (i, name) => `第 ${i} 步：${name}`,
    lChecking: (first, n) => `正在查 ${first}${n > 1 ? ` 等 ${n} 家` : ''}`, lJust: name => `刚看完 ${name}`,
    lElapsed: (h, m) => `已用 ${h ? h + ' 小时 ' : ''}${m} 分`, lEta: t => `按现在的速度，这一步约 ${t} 做完`,
    lSecs: n => `${n} 秒`, lMins: n => `${n} 分钟`, lHrs: (h, m) => `${h} 小时 ${m} 分`,
    lFeedWd: (name, srv, rows, blocked) => `${name}（${srv}）` + (blocked ? '这台服务器在限流，跳过，下次再查' : rows ? `搜到 ${rows} 个岗位` : '没有相关岗位'),
    lFeedEnrich: (name, st) => `${name}：` + (st === 'closed' ? '岗位已关闭' : '看完了'),
    hProgress: 'agent 进度', noWanted: '今天还没有你要的新岗位。', wantedLater: '采集完会列在这里。',
    secWanted: n => `你要的 ${n} 个`, secNoWanted: n => `今天没有你要的新岗位 · 其他 ${n} 个新岗位（不自动填）`,
    secOthers: n => `其他 ${n} 个新岗位（不自动填，按分数排）`, hWhy: '为什么不是你要的', noNewToday: '今天没有新岗位。',
    whyDir: d => `方向 ${d}，不自动填`, whyScore: (sc, min) => `${sc} 分，没到 ${min}`,
    newTitle: '今天的新岗位', njAll: '全部', njNone: '今天这个方向没有新岗位。',
    showAll: n => `展开全部 ${n} 个`, showLess: '收起', showTop: n => `· 先显示分数最高的 ${n} 个`,
    wProg: {ready: () => '已填好，去批准', server_busy: t => `约 ${t} 再填`, manual: () => '需手动申请', citizen: () => '只招公民，不自动填'},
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
    col: {todo: '准备中', filled: '已填写', submitted: '已申请', assessment: '笔试', interview: '面试', offer: 'Offer'},
    colTodoEmpty: '现在没有正在准备的申请', none: '暂无',
    filledGo: n => n ? `去批准全部 ${n} 份 →` : '去批准页 →', filledCard: d => `${d} 填好 · 点开看全部答案、批准`,
    filledApproved: d => `${d} 填好 · 已批准`, apFocusNote: '从“已填写”点进来：只勾选了这一份，下面直接点“批准选中的 1 份”就行。想一起批准别的，勾上它们。',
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
    kbEarlySum: n => `还有 ${n} 个问题没有答案，可以提前填；不填的话申请时遇到再问你`,
    kbSensitiveNote: '敏感问题：以后只会用你填的这个答案，不会让模型猜。', kbEarlyNote: '现在填好，以后申请表遇到就不用再问你。',
    kbYourAnswer: '你的回答', kbScopeAll: '以后都用这个答案', kbScopeCo: co => `只用于 ${co}`,
    kbOnForm: '表上的说明', kbSection: '表上所在部分：', kbShowAll: '展开全文', kbShowLess: '收起', kbSaveContinue: '保存并继续申请', kbSave: '保存', kbLater: '申请时再问我', kbCancel: '取消', kbDelete: '删除', kbEdit: '编辑',
    kbSensitive: '敏感', kbCat: {fixed: '固定信息', standard: '通用', company: '公司专用'}, kbUsed: n => `，用过 ${n} 次`,
    kbFilter: {all: '全部', fixed: '固定信息', standard: '通用', company: '公司专用', sensitive: '敏感'},
    kbHQ: '问题', kbHA: '答案', kbHC: '分类', kbNone: '没有符合条件的答案。',
    kbConfirmDelete: q => `确定删除这条答案吗？\n${q}\n删除后申请表遇到这个问题会重新问你。`,
    // 自动申请 and the pause switch (phase 4 step ⑥)
    pauseBtn: '暂停 ▾', resumeAgent: '继续', pauseT: '暂停 agent',
    pauseD: '不再采集、不读邮件、不准备新申请；正在填的这一份填完就停。dashboard 照常能用。',
    quitT: '退出 agent', quitD: '关掉后台程序。下次双击桌面上的 Job Agent 再启动。',
    quitWebOnly: '现在只开了网页（没有定时任务），在运行它的终端里按 Ctrl+C 关掉。',
    quitConfirm: '退出 agent？之后定时任务都不跑，直到你从桌面再启动它。',
    quitDone: 'agent 已退出', quitDoneText: '这个窗口可以关了。下次双击桌面上的 Job Agent 再启动；错过的任务启动时会补跑。',
    pausedStatus: t => `已暂停（${t} 起）`, pausedTitle: 'agent 已暂停',
    pausedText: t => `${t} 起。继续之前不采集、不读邮件、不准备新申请。`,
    autoTag: {queued: n => (n ? `排队中（第 ${n} 个）` : '排队中'), preparing: () => '正在填写…', needs_answer: n => `等你回答 ${n}`,
              needs_takeover: () => '需要接手', ready: () => '已填好', applied: d => `✓ 已申请 ${d}`},
    viewInApps: '在“我的申请”里查看', appliedBoxT: iso => `你 ${+iso.slice(5, 7)} 月 ${+iso.slice(8, 10)} 日已申请这个岗位`,
    appliedVia: byEmail => (byEmail ? '从收到的确认邮件发现' : '你标记的'), appliedNow: x => `现在：${x}`, appliedWaiting: '已申请，等回复',
    kAnswer: '等你回答', kTakeover: '需要接手', kFilled: '已填好', kStopped: '自动准备停了',
    autoWaiting: (a, q) => `${a} 份自动申请在等你回答：${q} 个问题（几份都问的只问一次）`,
    autoWaitingSub: cos => `${cos}。回答后 agent 自动回去填上`, goAnswer: '去回答',
    takeoverWhy: {form: '打不开申请表，agent 停下了', broke: '填的时候页面出了问题，agent 停下了', stuck: '有必填题填不上，agent 停下了',
                  resume: '这个方向还没设简历', other: 'agent 停下了'},
    takeoverSub: why => `${why}。材料都准备好了，可以手动申请`,
    apTitle: '已填好，等你批准', apSub: '每份下面写着 agent 改了什么、写了什么；其他题都是按你知识库里的原答案填的，不用看。',
    apDryT: '演练模式开着。', apDryD: '现在批准，agent 会重新打开网页、按存好的答案填好、核对公司和职位，然后只截图，不点提交。',
    apAll: '全选', apSort: '按匹配分排序', apMix: (n, i, g) => `${n} 份 · 实习 ${i} · 应届 ${g}`,
    apFootHint: '按匹配分从高到低提交，一份大约 3 分钟；提交时 Chrome 窗口会弹出来', apSel: n => `已选 ${n} 份`, apGo: n => `批准选中的 ${n} 份`,
    apConfirm: n => `批准这 ${n} 份？\n\n批准后如果某份申请的内容又改了（比如你改了答案、agent 重填），这份的批准会自动作废，要重新批准。`,
    apNone: '现在没有已填好、等你批准的申请。', apLoading: '正在加载…', apOffline: '连不上 agent（可能正在重启），5 秒后自动重试。', apMore: '展开 ▾', apLess: '收起 ▴', apScore: n => `匹配 ${Math.round(n)}`,
    apIntern: '实习', apGrad: '应届', apTailor: n => `简历微调 ${n} 处`, apLetter: 'cover letter', apWritten: n => `agent 写的回答 ${n}`,
    apSens: n => `敏感题 ${n}：按你的答案`, apBlank: n => `${n} 道选填题留空`, apVoid: '改过，批准已作废',
    apTailorT: n => `简历：微调了 ${n} 处`, apTailorHint: '（只换用词和顺序，事实和数字没动）', apWrittenT: n => `agent 写的回答（${n} 道）`,
    apSensT: n => `敏感题（${n} 道，按你知识库的答案）`, apKb: id => `依据：知识库第 ${id} 条`, apShowAll: '展开全文',
    apAllT: '全部答案', apAllHint: n => `${n} 题，按表上的顺序；鼠标移到一题上会出现“改”，改了只影响这份申请，除非你勾“也存进知识库”`, apChg: '改', apMine: '你改的', apByAgent: 'agent 写的', apBlankA: '（留空）', apFileA: '（文件，在这份申请里换）', apSaveKb: '也存进知识库，以后的申请都用这个答案', apSave: '保存', apCancel: '取消', apPickOne: '先选一个', apSaved: '已改好', apSavedVoid: '已改好；这份之前的批准作废了，要重新勾选批准',
    plAsk: '让 AI 润色', plBusy: 'AI 润色中…', plAfter: 'AI 润色后', plNote: '只改了措辞和顺序，没加新事实；绿色是改写较多的地方', plHint: '提醒（AI 没替你加）：', plUse: '用这个', plAgain: '再润色一次', plKeep: '保留我写的', plEmpty: '先写点什么，再让 AI 润色',
    apResume: '打开这份简历 PDF', apLetterPdf: '打开 cover letter', apShot: '看填好时的截图', apRest: n => `其他 ${n} 题按知识库原答案`, apEdit: '要改？去这份申请',
    apHandN: n => `${n} 份`, apHandT: '要你自己点提交', apHandHint: '这些网站提交时有人机验证，agent 不自己点。一次打开一份，大约 1–2 分钟填好',
    apHandOpen: '打开填好的表', apHandQueued: n => (n > 1 ? `排队中，前面还有 ${n - 1} 份` : '排队中，马上开始填'),
    apHandFilling: '正在填写…，Chrome 窗口会弹出来', apHandWaiting: '已填好，在弹出的 Chrome 窗口里检查，然后点提交。',
    apHandWaitingSub: '交上后这里会自动变成“已提交”。', apHandAgain: '窗口找不到？再打开一次', apHandCancel: '不交了，关掉',
    apHandDone: t => `已提交 ${t}（你点的）`, apHandClosed: '上次关掉了，没交', apHandStopped: '没打开成：',
    apHandBlocked: '上次自动提交被验证拦下，没交上', apHandRefused: '打不开：',
    apRecentT: '已批准的', apRecentHint: '提交完的会出现在“我的申请”；交不了的放到“要你接手”，写明原因',
    apQueued: n => `已批准 · 排第 ${n}`, apByHand: '已批准 · 这个系统有人机验证，agent 不自动交', apSubmitting: '正在提交…', apSubmitted: t => `已提交 ${t}`, apDryRun: '演练完成：填好并核对了，没点提交',
    apStopped: '没提交，已放到“要你接手”', apRefused: '没提交：批准后内容改过，要重新批准', apSeeIt: '去看看',
    apDone: (a, s) => `已批准 ${a} 份` + (s ? `；${s} 份内容刚变过，没批准，请刷新后再看` : ''),
    kApprove: '等你批准', approveRow: n => `${n} 份已填好，等你批准`, goApprove: '去批准', toApprove: '去批准提交',
    filledOne: '已填好，停在提交前一步', filledRow: n => `${n} 份已填好，停在提交前一步`,
    lookN: n => (n ? `有 ${n} 项需要你看一眼` : '全是知识库原答案'),
    stoppedRow: '自动准备停了：连续 3 份都需要接手',
    stoppedSub: '可能是网站有变化。看过这几份后可以重新打开；你在岗位详情里点的“现在开始”照常会做。', prepareOn: '继续自动准备',
    autoBtn: {idle: '自动申请', queued: '自动申请 · 排队中', preparing: '自动申请 · 正在填写', needs_answer: n => `自动申请 · 等你回答 ${n}`,
              needs_takeover: '自动申请 · 需要接手', ready: '自动申请 · 已填好', unsupported: ats => `自动申请（${ats ? ats + ' ' : '这个系统'}还不支持）`},
    autoTitle: '自动申请',
    autoIntro: 'agent 会选简历、写 cover letter、打开申请页填好每个问题，停在提交前一步。知识库里没有答案的问题会停下来问你。不会提交。',
    whileFill: '填写时', watch: '看着它填', watchD: '会弹出浏览器窗口，填的时候别点它', bg: '后台填', bgD: '看不到窗口，填完可以看截图', dflt: '（默认）',
    inLine: n => `现在排在第 ${n} 个，轮到时自动开始；也可以现在就开始。`,
    stepResume: '选择简历', resumeIs: r => `${r} 简历`, stepLetter: '写 cover letter', letterOk: '一页，事实核查通过',
    letterLook: p => `需要你看一眼：${p}`, letterNone: '还没写', letterWriting: '正在写…', preview: '预览',
    stepFill: '填写申请表', stepFillStop: '填写申请表：停下了',
    waitTurn: n => (n ? `排在第 ${n} 个` : '等前面的填完'), waitPaused: 'agent 已暂停，继续后才开始',
    prog: {start: '准备中…', cover_letter: '准备中…', open: '正在打开申请页…', answers: m => `正在匹配答案（共 ${m} 题）…`,
           fill: (d, m) => `正在填第 ${d} / ${m} 题…`},
    progWatch: '浏览器窗口里能看到',
    fillCounts: c => `${c.total} 题：` + [c.kb_exact + c.files ? `${c.kb_exact + c.files} 个用知识库原答案和文件` : '',
      c.kb_semantic ? `${c.kb_semantic} 个用相近答案` : '', c.generated ? `${c.generated} 个 agent 写的` : '',
      c.ask ? `${c.ask} 个空着等你` : '', c.blank ? `${c.blank} 个选填题留空` : ''].filter(Boolean).join('，'),
    shot: '看截图',
    stepAsk: '回答新问题', stepAskN: n => `回答 ${n} 个新问题`, askOnly: '表单里有知识库答不了的题才需要', askNone: '没有要你回答的',
    askHint: '回答会存进知识库。全部答完 agent 会重新打开申请页填上。',
    stepSubmit: '你检查后提交', submitNo: '没有你的批准不会提交',
    submitNow: '停在提交前一步。在“批准”页勾选并批准后，agent 才会提交。',
    takeoverNote: '简历、cover letter 和用到的答案都在这份申请的文件夹里，手动申请很快。连续 3 份需要接手，agent 会暂停自动准备并提醒你。',
    stopShot: '停下时的页面（点开放大）', filledShot: (i, n) => (n > 1 ? `第 ${i} 页，共 ${n} 页 · 点开放大` : '点开放大'), shotTitle: '填好的页面截图',
    lookT: '需要你看一眼', restSum: n => `另外 ${n} 项是知识库原答案和文件（一字不差）`,
    src: {cover_letter: 'agent 写的', generated: 'agent 写的', kb_semantic: '相近答案', page_filled: '页面自己填的', rule: '按你的规则'},
    whyLetter: '每个事实都在事实总表里找到出处。设置里可以让 cover letter 不再单独触发“看一眼”',
    whySemantic: kb => `你记录的是“${kb}”`, whySemanticSame: '用的是知识库里意思相同的另一条答案',
    whyPage: '不是 agent 填的，是页面自动填上的。在知识库里加上答案，下次就对了',
    fileName: {resume: '简历', cover_letter: 'Cover letter'},
    chooseOpt: '从表单选项里选…', anyOpts: '可多选', alsoAsk: n => `另外 ${n} 份申请也在问这题`,
    sensitiveNote: '敏感类问题 agent 不猜，只用你给的答案', companyDefault: '问的是某一家公司：默认只用于这家',
    sgPickFirst: '先选一个回答（或者写你自己的），再点保存', sgWhat: '在问什么', sgBest: '最推荐', sgMeaning: '意思：', sgBasis: '依据：', sgOwn: '都不合适，我自己写',
    sgPersonal: '这是你的个人选择，agent 不标推荐，也不替你选', sgUnknown: '这道 agent 猜不出来，要你自己写',
    sgGroupPick: 'agent 排好了推荐回答，点一个就行', sgGroupPickHint: '第一个是最推荐的，已经默认选中；点“保存并继续申请”就保存，并接着填那份申请',
    sgGroupOwn: '只有你知道', sgGroupOwnHint: '知识库和简历里都没有，agent 推不出来',
    sgAcceptAll: n => `不敏感的 ${n} 道都用“最推荐”？敏感的仍要一道一道选。`, sgAcceptBtn: n => `${n} 道全部用最推荐`,
    sgConfirmAll: n => `把这 ${n} 道都按“最推荐”保存？保存后会接着填对应的申请。`,
    saveAll: '保存这些答案并继续', startNow: '现在开始', startFirst: '排在最前，马上开始', filling: '正在填写…',
    toManual: '改为手动申请', retry: '再试一次', refill: '重新填写', submitP5: '检查并提交（阶段 5）', answerSome: '先回答至少一题',
    leftN: n => `已保存。还有 ${n} 题没回答，答完 agent 才会继续。`,
    stoppedNote: '自动准备停了（连续 3 份需要接手），但你点的“现在开始”照常会做。',
    pausedNote: 'agent 已暂停：点“现在开始”会排在最前，继续后马上开始。',
    noScheduler: '现在只开了网页，没有定时任务在运行：要等 agent 启动后才会开始。',
    unsupportedText: ats => `${ats ? ats + ' ' : '这个招聘系统'}的申请表 agent 还不会自动填，请用手动申请。`,
    kbFromOne: (co, n, titles) => (n > 1 ? `${co} · ${n} 份申请（${titles}）` : `${co} · ${titles}`),
    kbFromMany: (cos, n) => `${cos} · 共 ${n} 份申请`, kbMore: n => `另外 ${n} 个问题`,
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
    collectTitle: "Today's collection", wantedTitle: 'New jobs you want', collectDaily: t => `Runs every day at ${t}`,
    seeAllNew: n => (n ? `See all jobs (${n} new today)` : 'See all jobs'),
    cState: {done: '✓ Collected', running: 'Collecting…', not_started: 'Not started', missed: 'No collection today', failed: 'Collection failed'},
    cDoneSub: (a, b) => `Started ${a} · finished ${b}`, cRunningSub: a => `Started ${a}; counts appear when it finishes`,
    cNotStartedSub: t => `Starts today at ${t} (keep the computer on)`, cMissedSub: t => `The computer was off or asleep at ${t}; the agent catches up when it runs`,
    cFailedSub: (b, e) => `Stopped ${b}${e ? ' · ' + e : ''}`,
    tNew: 'New jobs', tNewSub: 'All directions, duplicates removed', tWanted: 'Jobs you want', tFilled: 'Filled, waiting for your approval',
    tLater: 'Counted when collection finishes', wantedRule: (dirs, min) => [dirs, min != null ? `score ${min}+` : ''].filter(Boolean).join(' · '),
    fBusy: n => `${n} waiting for the server`, fManual: n => `${n} to apply by hand`, fOther: n => `${n} in line or in progress`,
    lStep: {lists: 'GitHub job lists', boards: 'Company boards', workday: 'Workday career sites', enrich: 'Job details', h1b: 'H-1B records', score: 'Scoring'},
    lTodo: {lists: '', boards: 'Greenhouse / Lever / Ashby', workday: '', enrich: 'JD, pay, still open?', h1b: 'Has the company sponsored before?', score: 'Finds the jobs you want'},
    lUnit: {workday: 'sites', enrich: 'jobs', h1b: 'companies'}, lNow: (i, name) => `Step ${i}: ${name}`,
    lChecking: (first, n) => `checking ${first}${n > 1 ? ` and ${n - 1} more` : ''}`, lJust: name => `just did ${name}`,
    lElapsed: (h, m) => `${h ? h + ' h ' : ''}${m} min so far`, lEta: t => `this step done around ${t} at this pace`,
    lSecs: n => `${n} s`, lMins: n => `${n} min`, lHrs: (h, m) => `${h} h ${m} min`,
    lFeedWd: (name, srv, rows, blocked) => `${name} (${srv}): ` + (blocked ? 'server is limiting us, skipped until next time' : rows ? `${rows} matching jobs` : 'nothing matching'),
    lFeedEnrich: (name, st) => `${name}: ` + (st === 'closed' ? 'job closed' : 'done'),
    hProgress: 'Agent progress', noWanted: 'No new jobs you want today yet.', wantedLater: 'They will be listed here after collection.',
    secWanted: n => `${n} you want`, secNoWanted: n => `No new jobs you want today · ${n} other new jobs (not filled automatically)`,
    secOthers: n => `${n} other new jobs (not filled automatically, by score)`, hWhy: 'Why not', noNewToday: 'No new jobs today.',
    whyDir: d => `${d}, not filled automatically`, whyScore: (sc, min) => `${sc} points, below ${min}`,
    newTitle: "Today's new jobs", njAll: 'All', njNone: 'No new jobs in this direction today.',
    showAll: n => `Show all ${n}`, showLess: 'Show less', showTop: n => `· the top ${n} by score`,
    wProg: {ready: () => 'Filled, approve it', server_busy: t => `Retry ~${t}`, manual: () => 'Apply by hand', citizen: () => 'Citizens only, not filled'},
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
    col: {todo: 'Preparing', filled: 'Filled', submitted: 'Applied', assessment: 'Assessment', interview: 'Interview', offer: 'Offer'},
    colTodoEmpty: 'Nothing is being prepared right now', none: 'None',
    filledGo: n => n ? `Approve all ${n} →` : 'Go to approvals →', filledCard: d => `Filled ${d} · open to see every answer and approve`,
    filledApproved: d => `Filled ${d} · approved`, apFocusNote: 'Opened from “Filled”: only this one is ticked, so “Approve 1 selected” below approves just it. Tick others to approve them too.',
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
    kbEarlySum: n => `${n} more question${n === 1 ? ' has' : 's have'} no answer yet. Answer early, or be asked when an application meets ${n === 1 ? 'it' : 'them'}`,
    kbSensitiveNote: 'Sensitive: only the answer you give here will ever be used; the model never guesses.', kbEarlyNote: 'Answer now and forms will not have to ask you later.',
    kbYourAnswer: 'Your answer', kbScopeAll: 'Use for every application', kbScopeCo: co => `Only for ${co}`,
    kbOnForm: 'On the form', kbSection: 'On the form under ', kbShowAll: 'Show all', kbShowLess: 'Show less', kbSaveContinue: 'Save and continue', kbSave: 'Save', kbLater: 'Ask me later', kbCancel: 'Cancel', kbDelete: 'Delete', kbEdit: 'Edit',
    kbSensitive: 'Sensitive', kbCat: {fixed: 'Fixed', standard: 'General', company: 'Company only'}, kbUsed: n => `, used ${n}×`,
    kbFilter: {all: 'All', fixed: 'Fixed', standard: 'General', company: 'Company only', sensitive: 'Sensitive'},
    kbHQ: 'Question', kbHA: 'Answer', kbHC: 'Kind', kbNone: 'No answers match.',
    kbConfirmDelete: q => `Delete this answer?\n${q}\nForms that ask it will ask you again.`,
    // 自动申请 and the pause switch (phase 4 step ⑥)
    pauseBtn: 'Pause ▾', resumeAgent: 'Resume', pauseT: 'Pause the agent',
    pauseD: 'No collecting, no email checks, no new applications. The one being filled now is finished first. The dashboard keeps working.',
    quitT: 'Quit the agent', quitD: 'Closes the background program. Double-click Job Agent on the Desktop to start it again.',
    quitWebOnly: 'Only the dashboard runs now (no scheduled tasks): stop it with Ctrl+C in its terminal.',
    quitConfirm: 'Quit the agent? Scheduled tasks stop until you start it again from the Desktop.',
    quitDone: 'The agent has quit', quitDoneText: 'You can close this window. Double-click Job Agent on the Desktop to start it again; missed tasks catch up when it starts.',
    pausedStatus: t => `Paused since ${t}`, pausedTitle: 'The agent is paused',
    pausedText: t => `Since ${t}. No collecting, no email checks, no new applications until you resume.`,
    autoTag: {queued: n => (n ? `In line (${n})` : 'In line'), preparing: () => 'Filling…', needs_answer: n => `Answer ${n}`,
              needs_takeover: () => 'Needs you', ready: () => 'Filled', applied: d => `✓ Applied ${d}`},
    viewInApps: 'View in Applications', appliedBoxT: iso => `You applied to this job on ${md(iso)}`,
    appliedVia: byEmail => (byEmail ? 'Found from the confirmation email' : 'Marked by you'), appliedNow: x => `Now: ${x}`, appliedWaiting: 'Applied, waiting to hear back',
    kAnswer: 'Answer', kTakeover: 'Take over', kFilled: 'Filled', kStopped: 'Stopped',
    autoWaiting: (a, q) => `${a} application${a === 1 ? ' is' : 's are'} waiting for answers: ${q} question${q === 1 ? '' : 's'} (asked once even when several applications ask)`,
    autoWaitingSub: cos => `${cos}. Answer once and the agent goes back and fills them in.`, goAnswer: 'Answer',
    takeoverWhy: {form: 'The form would not open, so the agent stopped', broke: 'The page broke while filling, so the agent stopped',
                  stuck: 'Some required questions could not be filled', resume: 'No resume is set for this direction', other: 'The agent stopped'},
    takeoverSub: why => `${why}. Your materials are ready for a manual application.`,
    apTitle: 'Filled, waiting for your approval', apSub: 'Each one lists what the agent changed or wrote; every other answer is your own knowledge-base answer.',
    apDryT: 'Dry run is on.', apDryD: 'Approving now makes the agent open the form again, fill it from the saved answers, check the company and title, and take a screenshot. It does not click submit.',
    apAll: 'Select all', apSort: 'Best match first', apMix: (n, i, g) => `${n} · ${i} internships · ${g} new grad`,
    apFootHint: 'Submitted best match first, about 3 minutes each; a Chrome window opens while it submits', apSel: n => `${n} selected`, apGo: n => `Approve ${n} selected`,
    apConfirm: n => `Approve these ${n}?\n\nIf an application changes after you approve it (you edit an answer, the agent fills it again), its approval no longer counts and it needs approving again.`,
    apNone: 'Nothing is filled and waiting for approval right now.', apLoading: 'Loading…', apOffline: 'Cannot reach the agent (it may be restarting); trying again in 5 seconds.', apMore: 'More ▾', apLess: 'Less ▴', apScore: n => `Match ${Math.round(n)}`,
    apIntern: 'Internship', apGrad: 'New grad', apTailor: n => `Resume tailored: ${n}`, apLetter: 'cover letter', apWritten: n => `Written by the agent: ${n}`,
    apSens: n => `Sensitive: ${n}, your answers`, apBlank: n => `${n} optional left blank`, apVoid: 'Changed, approval void',
    apTailorT: n => `Resume: ${n} changes`, apTailorHint: '(wording and order only; facts and numbers unchanged)', apWrittenT: n => `Written by the agent (${n})`,
    apSensT: n => `Sensitive questions (${n}, your knowledge-base answers)`, apKb: id => `From entry ${id}`, apShowAll: 'Show all',
    apAllT: 'All answers', apAllHint: n => `${n} questions, in the form's order. Hover one to change it; a change only affects this application unless you tick “also save to the knowledge base”`, apChg: 'change', apMine: 'yours', apByAgent: 'by the agent', apBlankA: '(left blank)', apFileA: '(a file; change it in the application)', apSaveKb: 'Also save to the knowledge base, for every later application', apSave: 'Save', apCancel: 'Cancel', apPickOne: 'Pick one first', apSaved: 'Changed', apSavedVoid: 'Changed. The earlier approval of this one is void; approve it again',
    plAsk: 'Polish with AI', plBusy: 'Polishing…', plAfter: 'Polished by AI', plNote: 'Wording and order only, no new facts; green marks bigger rewrites', plHint: 'You could add (the AI did not): ', plUse: 'Use this', plAgain: 'Try again', plKeep: 'Keep mine', plEmpty: 'Write something first, then polish it',
    apResume: 'Open this resume (PDF)', apLetterPdf: 'Open the cover letter', apShot: 'See the filled form', apRest: n => `${n} more, your own answers`, apEdit: 'Change something? Open it',
    apHandN: n => `${n}`, apHandT: 'You click submit', apHandHint: 'These sites have a captcha at submit, so the agent does not click. One at a time, about 1–2 minutes to fill',
    apHandOpen: 'Open the filled form', apHandQueued: n => (n > 1 ? `In line, ${n - 1} before it` : 'In line, starting now'),
    apHandFilling: 'Filling… a Chrome window opens', apHandWaiting: 'Filled. Check it in the Chrome window, then click submit.',
    apHandWaitingSub: 'Once it goes in, this turns into “Submitted”.', apHandAgain: 'Lost the window? Open it again', apHandCancel: 'Not now, close it',
    apHandDone: t => `Submitted ${t} (by you)`, apHandClosed: 'Closed last time, not submitted', apHandStopped: 'Could not open: ',
    apHandBlocked: 'Last automatic submit was stopped by a captcha, not sent', apHandRefused: 'Cannot open: ',
    apRecentT: 'Approved', apRecentHint: 'Submitted ones move to My applications; ones that could not be submitted go to Take over, with the reason',
    apQueued: n => `Approved · #${n} in line`, apByHand: 'Approved · this system has a captcha, the agent does not submit it', apSubmitting: 'Submitting…', apSubmitted: t => `Submitted ${t}`, apDryRun: 'Dry run done: filled and checked, not submitted',
    apStopped: 'Not submitted: moved to Take over', apRefused: 'Not submitted: it changed after approval, approve again', apSeeIt: 'Look',
    apDone: (a, s) => `${a} approved` + (s ? `; ${s} changed just now and were not approved, refresh and look again` : ''),
    kApprove: 'Approve', approveRow: n => `${n} applications are filled and waiting for your approval`, goApprove: 'Approve', toApprove: 'Go to approve',
    filledOne: 'Filled, stopped before submit', filledRow: n => `${n} applications are filled, stopped before submit`,
    lookN: n => (n ? `${n} thing${n === 1 ? '' : 's'} worth a look` : 'all your saved answers, word for word'),
    stoppedRow: 'Auto-preparing stopped: 3 applications in a row needed you',
    stoppedSub: 'A site may have changed. Look at those, then turn it back on. “Start now” in a job still works meanwhile.', prepareOn: 'Turn auto-preparing back on',
    autoBtn: {idle: 'Auto-apply', queued: 'Auto-apply · in line', preparing: 'Auto-apply · filling', needs_answer: n => `Auto-apply · answer ${n}`,
              needs_takeover: 'Auto-apply · needs you', ready: 'Auto-apply · filled', unsupported: ats => `Auto-apply (${ats || 'this system'}: not yet)`},
    autoTitle: 'Auto-apply',
    autoIntro: 'The agent picks the resume, writes the cover letter, opens the application page and fills every question, then stops before submit. Questions your saved answers do not cover are asked here. Nothing is submitted.',
    whileFill: 'While it fills', watch: 'Watch it fill', watchD: 'A browser window opens; please do not click in it', bg: 'In the background',
    bgD: 'No window; you can see the screenshot afterwards', dflt: ' (default)',
    inLine: n => `In line: ${n}. It starts on its own when its turn comes, or start it now.`,
    stepResume: 'Choose the resume', resumeIs: r => `${r} resume`, stepLetter: 'Write the cover letter', letterOk: 'One page, every fact checked',
    letterLook: p => `Worth a look: ${p}`, letterNone: 'Not written yet', letterWriting: 'Writing…', preview: 'Preview',
    stepFill: 'Fill the application', stepFillStop: 'Fill the application: stopped',
    waitTurn: n => (n ? `In line: ${n}` : 'After the ones ahead of it'), waitPaused: 'The agent is paused; it starts after you resume',
    prog: {start: 'Getting ready…', cover_letter: 'Getting ready…', open: 'Opening the application page…', answers: m => `Matching answers (${m} questions)…`,
           fill: (d, m) => `Filling question ${d} of ${m}…`},
    progWatch: 'you can watch it in the browser window',
    fillCounts: c => `${c.total} questions: ` + [c.kb_exact + c.files ? `${c.kb_exact + c.files} from your saved answers and files` : '',
      c.kb_semantic ? `${c.kb_semantic} close match${c.kb_semantic === 1 ? '' : 'es'}` : '', c.generated ? `${c.generated} written by the agent` : '',
      c.ask ? `${c.ask} left blank for you` : '', c.blank ? `${c.blank} optional one${c.blank === 1 ? '' : 's'} left blank` : ''].filter(Boolean).join(', '),
    shot: 'Screenshot',
    stepAsk: 'Answer new questions', stepAskN: n => `Answer ${n} new question${n === 1 ? '' : 's'}`,
    askOnly: 'Only if the form asks something your answers do not cover', askNone: 'Nothing to answer',
    askHint: 'Your answers go into your saved answers. When all are answered the agent reopens the page and fills them in.',
    stepSubmit: 'You check, then it is submitted', submitNo: 'Nothing is submitted without your approval',
    submitNow: 'Stopped before submit. The agent submits it only after you approve it on the approval page.',
    takeoverNote: 'Your resume, cover letter and the answers it used are in this application\'s folder, so applying yourself is quick. Three takeovers in a row pause auto-preparing and tell you.',
    stopShot: 'Where it stopped (click to enlarge)', filledShot: (i, n) => (n > 1 ? `Page ${i} of ${n} · click to enlarge` : 'Click to enlarge'),
    shotTitle: 'Screenshot of the filled page',
    lookT: 'Worth a look', restSum: n => `${n} more from your saved answers and files (word for word)`,
    src: {cover_letter: 'Written by the agent', generated: 'Written by the agent', kb_semantic: 'Close match', page_filled: 'Filled by the page', rule: 'By your rule'},
    whyLetter: 'Every fact was found in your fact sheet. Settings can stop the cover letter alone from asking for a look.',
    whySemantic: kb => `Your saved answer is “${kb}”`, whySemanticSame: 'From another saved answer that means the same',
    whyPage: 'The agent did not fill this; the page did. Add your answer to fix it next time.',
    fileName: {resume: 'Resume', cover_letter: 'Cover letter'},
    chooseOpt: 'Choose from the form\'s options…', anyOpts: 'Choose any', alsoAsk: n => `${n} more application${n === 1 ? ' asks' : 's ask'} this too`,
    sensitiveNote: 'Sensitive: the agent never guesses these', companyDefault: 'Asks about one company: saved for it only by default',
    sgPickFirst: 'Pick an answer (or write your own) first, then save', sgWhat: 'What it asks', sgBest: 'Recommended', sgMeaning: 'Means: ', sgBasis: 'Because: ', sgOwn: 'None of these, I\'ll write my own',
    sgPersonal: 'Your own choice: the agent recommends nothing and does not choose for you', sgUnknown: 'The agent cannot work this out: please answer it',
    sgGroupPick: 'Recommended answers ready: pick one', sgGroupPickHint: 'The first is recommended and already picked; "Save and continue" saves it and goes on with that application',
    sgGroupOwn: 'Only you know', sgGroupOwnHint: 'Not in your knowledge base or resume, so the agent cannot work it out',
    sgAcceptAll: n => `Use the recommended answer for all ${n} questions that are not sensitive? Sensitive ones are still picked one by one.`,
    sgAcceptBtn: n => `Use recommended for all ${n}`,
    sgConfirmAll: n => `Save the recommended answer for these ${n} questions? The applications then continue.`,
    saveAll: 'Save these answers and continue', startNow: 'Start now', startFirst: 'First in line, starting soon', filling: 'Filling…',
    toManual: 'Apply myself instead', retry: 'Try again', refill: 'Fill again', submitP5: 'Check and submit (phase 5)', answerSome: 'Answer at least one question first',
    leftN: n => `Saved. ${n} question${n === 1 ? ' is' : 's are'} still open; the agent continues once all are answered.`,
    stoppedNote: 'Auto-preparing is stopped (3 takeovers in a row), but “Start now” still works.',
    pausedNote: 'The agent is paused: “Start now” puts this first, and it starts after you resume.',
    noScheduler: 'Only the dashboard runs now, no scheduled tasks: it starts once the agent runs.',
    unsupportedText: ats => `${ats || 'This hiring system'}'s forms cannot be filled automatically yet. Apply manually.`,
    kbFromOne: (co, n, titles) => (n > 1 ? `${co} · ${n} applications (${titles})` : `${co} · ${titles}`),
    kbFromMany: (cos, n) => `${cos} · ${n} applications`, kbMore: n => `${n} more question${n === 1 ? '' : 's'}`,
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
  const done = j.auto && j.auto.state === 'applied' ? ' applied' : '';       // already applied: stays listed, dimmed (D60)
  return `<div class="row click${done}" data-id="${esc(j.id)}"><span class="co">${esc(j.company)}</span><span>${esc(j.title)}${autoTagHtml(j)}</span>`
    + `<span class="tag ${TAG[j.direction] || ''}">${esc(label(j.direction))}</span><span class="small">${esc(shortLoc(j.location))}</span>`
    + `<span class="score">${Math.round(j.score)}</span>${sponsorCell(j)}${last}</div>`;
}
function flash(msg) { alert(msg); }
const AUTO_CLS = {queued: 't-gray', preparing: 't-cyan', needs_answer: 't-blue', needs_takeover: 't-red', ready: 't-green', applied: 't-gray'};
function autoTagHtml(j) {           // where its auto application stands; other hiring systems say why in the panel
  const a = j.auto, s = S();
  return a && s.autoTag[a.state] ? ` <span class="tag sm atag ${AUTO_CLS[a.state]}">${esc(s.autoTag[a.state](a.state === 'applied' ? md(a.date) : a.n))}</span>` : '';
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
  renderAll(true);
}
document.querySelectorAll('.lang button').forEach(b => b.addEventListener('click', () => setLang(b.dataset.lang)));

// ---------------------------------------------------------------- navigation
function go(id) {
  document.querySelectorAll('section.page').forEach(p => p.classList.toggle('on', p.id === id));
  document.querySelectorAll('nav button').forEach(b => b.dataset.page === id ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current'));
  window.scrollTo(0, 0);
  if (id === 'approve') {
    if (!apFocus || apFocus.startsWith('done:')) { apFocus = apFocusShown = null; apOff.clear(); }   // a plain visit: everything ticked again
    if (!apData) { $('apBar').hidden = $('apFoot').hidden = true; $('apList').innerHTML = `<div class="ap-empty">${esc(S().apLoading)}</div>`; }
    loadApprove();
  }
}
document.querySelectorAll('nav button').forEach(b => b.addEventListener('click', () => go(b.dataset.page)));
document.addEventListener('click', e => { const g = e.target.closest('[data-goto]'); if (g) go(g.dataset.goto); });

// ---------------------------------------------------------------- header
function whenShort(iso) {
  if (!iso) return '';
  return (iso.slice(0, 10) === new Date().toLocaleDateString('en-CA') ? '' : md(iso) + ' ') + iso.slice(11, 16);
}
function renderAgent() {
  const a = status.agent || {}, s = S(), btn = $('pauseBtn');
  btn.textContent = a.paused ? s.resumeAgent : s.pauseBtn;
  btn.classList.toggle('go', !!a.paused);
  btn.hidden = status.agent === undefined;
  $('dot').classList.toggle('paused', !!a.paused);
  $('doQuit').disabled = !a.scheduler;
  $('quitD').textContent = a.scheduler ? s.quitD : s.quitWebOnly;
  $('pausedBanner').hidden = !a.paused;
  $('pausedText').textContent = s.pausedText(whenShort(a.paused_at));
}
function renderStatus() {
  renderAgent();
  if (lastError) { $('status').textContent = S().offline(lastError); return; }
  if (status.agent && status.agent.paused) { $('status').textContent = S().pausedStatus(whenShort(status.agent.paused_at)); return; }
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
function coList(cos) {
  const m = new Map();
  cos.forEach(c => m.set(c, (m.get(c) || 0) + 1));
  return [...m].map(([c, n]) => (n > 1 ? `${c} ×${n}` : c)).join(S().listSep);
}
function autoRows() {
  const a = todayData && todayData.auto, s = S(), rows = [];
  if (!a) return rows;
  if (a.stopped) rows.push(`<div class="row"><span class="tag t-red">${esc(s.kStopped)}</span><div>${esc(s.stoppedRow)}`
    + `<div class="small">${esc(s.stoppedSub)}</div></div><button class="btn primary" data-prepare-on>${esc(s.prepareOn)}</button></div>`);
  if (a.waiting.apps) rows.push(`<div class="row"><span class="tag t-blue">${esc(s.kAnswer)}</span><div>${esc(s.autoWaiting(a.waiting.apps, a.waiting.questions))}`
    + `<div class="small">${esc(s.autoWaitingSub(coList(a.waiting.companies)))}</div></div><button class="btn primary" data-goto="kb">${esc(s.goAnswer)}</button></div>`);
  for (const t of a.takeover) rows.push(`<div class="row"><span class="tag t-red">${esc(s.kTakeover)}</span><div><span class="co">${esc(t.company)}</span> ${esc(t.title)}`
    + `<div class="small">${esc(s.takeoverSub(s.takeoverWhy[t.code] || s.takeoverWhy.other))}</div></div><button class="btn" data-auto-job="${esc(t.job_id)}">${esc(s.view)}</button></div>`);
  if (a.ready.length) rows.push(`<div class="row"><span class="tag t-green">${esc(s.kApprove)}</span><div>${esc(s.approveRow(a.ready.length))}`
    + `<div class="small">${esc(coList(a.ready.map(r => r.company)))}</div></div><button class="btn primary" data-goto="approve">${esc(s.goApprove)}</button></div>`);
  return rows;
}
function todoRows() {
  const s = S(), rows = autoRows();
  if (!mailTodo) return rows;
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
  renderCollect(t.collect, t.baseline_today);
  const st = t.stats;
  $('stats').innerHTML = [[st.applied, s.applied], [st.waiting, s.waiting], [st.interview, s.interview], [st.rejected, s.rejected]]
    .map(([n, l]) => `<div class="tile"><b>${n}</b><span>${esc(l)}</span></div>`).join('');
}

const PROG_CLS = {...AUTO_CLS, server_busy: 't-teal', manual: 't-gray', citizen: 't-gray'};
function progressTag(p) {
  const s = S(), hm = iso => (iso || '').slice(11, 16);
  const f = s.wProg[p.state] || s.autoTag[p.state];
  if (!f) return '';
  const arg = p.state === 'server_busy' ? hm(p.until) : p.state === 'applied' ? md(p.date) : p.n;
  return `<span class="tag sm ${PROG_CLS[p.state] || 't-gray'}">${esc(f(arg))}</span>`;
}
function renderCollect(c, baselineToday) {     // "today's collection": did it run, how many new jobs, which ones you want
  if (!c) return;
  const s = S(), hm = iso => (iso || '').slice(11, 16);
  $('collectWhen').textContent = s.collectDaily(c.next_at);
  const sub = {done: s.cDoneSub(hm(c.started_at), hm(c.finished_at)), running: s.cRunningSub(hm(c.started_at)),
               not_started: s.cNotStartedSub(c.next_at), missed: s.cMissedSub(c.next_at), failed: s.cFailedSub(hm(c.finished_at), c.error)}[c.state];
  const cls = {done: 'ok', running: 'run', not_started: 'wait', missed: 'bad', failed: 'bad'}[c.state];
  const tile = (big, lines, extra = '') => `<div class="tile ${extra}">${big}${lines.filter(Boolean).map(l => `<span>${esc(l)}</span>`).join('')}</div>`;
  const later = c.state === 'running';
  const n = v => `<b>${later ? '—' : v}</b>`;
  const rule = c.wanted_rule || {};
  const others = c.wanted.length - c.filled - c.server_busy - c.manual;
  const filledSub = later ? s.tLater : [c.server_busy && s.fBusy(c.server_busy), c.manual && s.fManual(c.manual), others > 0 && s.fOther(others)]
    .filter(Boolean).join(' · ');
  $('collectTiles').innerHTML = [
    tile(`<b class="state ${cls}">${esc(s.cState[c.state])}</b>`, [sub]),
    tile(n(c.new_count), [s.tNew, later ? s.tLater : s.tNewSub]),
    tile(n(c.wanted.length), [s.tWanted, s.wantedRule((rule.directions || []).map(label).join(' / '), rule.min_score)], 'hi'),
    tile(n(c.filled), [s.tFilled, filledSub]),
  ].join('');
  $('seeAll').textContent = s.seeAllNew(c.new_count);
  renderNewJobs(c, later, baselineToday);
  renderLive(c.live);
  clearTimeout(collectTimer);                    // while collecting: just this block, every 10 seconds (D92)
  collectTimer = later ? setTimeout(pollCollect, 10000) : null;
}
let collectTimer = null;
const TOP_OTHERS = 5, FOLD_OVER = 8;           // fold the other new jobs when there are more than 8 (D92)
function renderNewJobs(c, later, baselineToday) {   // today's new jobs under the tiles, by direction: wanted ones first, then the rest
  const box = $('newList'), s = S();
  box.hidden = later || c.state === 'not_started' || c.state === 'missed' || (c.state === 'failed' && !c.new_count);
  if (box.hidden) return;
  if (!c.new_count) { box.innerHTML = `<div class="empty-row">${esc(baselineToday ? s.baselineToday : s.noNewToday)}</div>`; return; }
  const all = [...c.wanted, ...(c.others || [])];
  const dirs = [...new Set(all.map(j => j.direction))].sort((a, b) => all.filter(j => j.direction === b).length - all.filter(j => j.direction === a).length);
  let dir = localStorage.getItem('newJobsDir') || 'all';
  if (dir !== 'all' && !dirs.includes(dir)) dir = 'all';
  const pick = list => dir === 'all' ? list : list.filter(j => j.direction === dir);
  const wanted = pick(c.wanted), others = pick(c.others || []);
  const btn = (v, text, n) => `<button type="button" data-njdir="${esc(v)}" class="${v === dir ? 'on' : ''}">${esc(text)} ${n}</button>`;
  let html = `<div class="njbar"><h4>${esc(s.newTitle)}</h4><div class="seg" role="group">${btn('all', s.njAll, all.length)}`
    + dirs.map(d => btn(d, label(d), all.filter(j => j.direction === d).length)).join('') + '</div></div>';
  const cells = (j, last) => `<div class="row click" data-id="${esc(j.id)}"><span class="co">${esc(j.company)}</span><span>${esc(j.title)}</span>`
    + `<span class="tag ${TAG[j.direction] || ''}">${esc(label(j.direction))}</span><span class="small">${esc(shortLoc(j.location))}</span>`
    + `<span class="score">${Math.round(j.score)}</span>${last}</div>`;
  const why = j => j.why.kind === 'direction' ? s.whyDir(label(j.direction)) : s.whyScore(Math.round(j.score), j.why.min);
  const hdr = last => `<div class="row hdr">${[s.hCo, s.hTitle, s.hDir, s.hLoc, s.hScore, last].map(h => `<span>${esc(h)}</span>`).join('')}</div>`;
  if (wanted.length) {
    html += `<div class="sec">${esc(s.secWanted(wanted.length))}</div>` + hdr(s.hProgress)
      + wanted.map(j => cells(j, `<span>${progressTag(j.progress)}</span>`)).join('');
    if (others.length) html += `<div class="sec">${esc(s.secOthers(others.length))}</div>`;
  } else if (others.length) {
    if (dir === 'all') html += `<div class="sec">${esc(s.secNoWanted(others.length))}</div>`;
    html += hdr(s.hWhy);
  } else {
    html += `<div class="empty-row">${esc(s.njNone)}</div>`;
  }
  const fold = others.length > FOLD_OVER, open = localStorage.getItem('newJobsOpen') === '1';
  const shown = fold && !open ? others.slice(0, TOP_OTHERS) : others;
  html += shown.map(j => cells(j, `<span class="why">${esc(why(j))}</span>`)).join('');
  if (fold) html += `<div class="more"><button class="link" id="newJobsFold">${esc(open ? s.showLess : s.showAll(others.length))}</button>`
    + (open ? '' : ` <span class="small">${esc(s.showTop(TOP_OTHERS))}</span>`) + '</div>';
  box.innerHTML = html;
}
document.addEventListener('click', e => {
  const d = e.target.closest('[data-njdir]');
  if (d) localStorage.setItem('newJobsDir', d.dataset.njdir);                                     // remembered (D92)
  else if (e.target.closest('#newJobsFold')) localStorage.setItem('newJobsOpen', localStorage.getItem('newJobsOpen') === '1' ? '0' : '1');
  else return;
  if (todayData) renderNewJobs(todayData.collect, todayData.collect.state === 'running', todayData.baseline_today);
});
async function pollCollect() {
  try {
    const t = await api('/api/today');
    if (t.collect && t.collect.state !== 'running') return refresh(true);
    todayData = t;
    renderToday();
  } catch (err) {
    collectTimer = setTimeout(pollCollect, 10000);
  }
}
function renderLive(L) {
  const box = $('collectLive');
  box.hidden = !L;
  if (!L) return;
  const s = S(), hm = iso => (iso || '').slice(11, 16), ms = iso => new Date(iso).getTime();
  const clock = t => new Date(t).toTimeString().slice(0, 5);
  const dur = (a, b) => { const sec = Math.max(0, Math.round((ms(b) - ms(a)) / 1000)); const min = Math.round(sec / 60); return sec < 90 ? s.lSecs(sec) : min < 90 ? s.lMins(min) : s.lHrs(Math.floor(min / 60), min % 60); };
  const i = L.steps.findIndex(x => x.key === L.step), cur = L.steps[i] || {};
  const total = cur.total || 0, done = cur.done || 0;
  let what = '';
  if (L.step === 'workday' && L.current.length) what = s.lChecking(L.current[0], L.current.length);
  else if (L.step === 'enrich' && L.feed.length && L.feed[0].name) what = s.lJust(L.feed[0].name);
  const count = total ? `${done} / ${total} ${s.lUnit[L.step] || ''}` : '';
  const up = Math.round((Date.now() - ms(L.started_at)) / 60000);
  let right = s.lElapsed(Math.floor(up / 60), up % 60);
  if (total && done >= 5 && cur.started) {
    const left = (Date.now() - ms(cur.started)) / done * (total - done);
    right += ' · ' + s.lEta(clock(Date.now() + left));
  }
  const steps = L.steps.map(x => {
    const cls = x.finished ? 'done' : x.key === L.step ? 'on' : 'todo';
    const sub = x.finished ? `${hm(x.started)} · ${dur(x.started, x.finished)}`
      : x.key === L.step ? (x.total ? `${x.done} / ${x.total} ${s.lUnit[x.key] || ''}` : '') : s.lTodo[x.key];
    return `<div class="step ${cls}"><b>${x.finished ? '✓ ' : ''}${esc(s.lStep[x.key])}</b>${esc(sub)}</div>`;
  }).join('');
  const feed = L.feed.map(f => `<span>${esc(hm(f.at))}</span>${esc(L.step === 'workday' ? s.lFeedWd(f.name, f.server, f.rows, f.blocked) : s.lFeedEnrich(f.name, f.status))}`).join('<br>');
  box.innerHTML = `<div class="now"><span><b>${esc(s.lNow(i + 1, s.lStep[L.step] || ''))}</b>${count ? ' · ' + esc(count) : ''}${what ? ' · ' + esc(what) : ''}</span>`
    + `<span class="small">${esc(right)}</span></div>`
    + `<div class="bar"><i style="width:${total ? Math.round(100 * done / total) : 0}%"></i></div>`
    + `<div class="steps">${steps}</div>` + (feed ? `<div class="feed">${feed}</div>` : '');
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
  $('dFootAuto').hidden = jobView !== 'auto';
  const ab = $('dAuto'), ad = autoData;
  const applied = !!(j.application && j.application.applied);
  ab.hidden = !ad || ad.state === 'done' || applied;
  $('dManual').hidden = applied;
  $('dInApps').hidden = !applied;
  $('dManual').classList.toggle('primary', ab.hidden);
  if (ad) {
    const b = s.autoBtn[ad.state] || s.autoBtn.idle;
    ab.textContent = typeof b === 'function' ? b(ad.state === 'unsupported' ? ad.ats : ad.questions.length) : b;
    ab.disabled = ad.state === 'unsupported';
    ab.title = ad.state === 'unsupported' ? s.unsupportedText(ad.ats) : '';
  }
  const btn = $('dApplied');
  btn.disabled = !!j.application;
  btn.textContent = j.application ? s.inApps : s.markSubmitted;
  $('dLink').href = j.url;
  if (jobView === 'manual') { renderManual(); return; }
  const r = j.reasons || {};
  $('dMeta').textContent = s.meta(shortLoc(j.location), j.job_type === 'intern' ? s.intern : s.fullTime, daysAgo(j.posted), Math.round(j.score));
  if (jobView === 'auto') { renderAuto(); return; }
  const li = a => a.map(x => `<li>${esc(tr(x))}</li>`).join('');
  let h = '';
  if (applied) {
    const ap = j.application;
    h += `<div class="applied-box"><b>${esc(s.appliedBoxT(ap.applied_at || ''))}</b><span class="small">${esc(s.appliedVia(ap.by_email))} · `
      + `${esc(s.appliedNow(ap.status === 'submitted' ? s.appliedWaiting : s.status[ap.status] || ap.status))}</span></div>`;
  }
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
async function openJob(id, view) {
  [openJobData, autoData] = await Promise.all([api('/api/jobs/' + encodeURIComponent(id)),
                                               api(`/api/jobs/${encodeURIComponent(id)}/auto`).catch(() => null)]);
  jobView = view === 'auto' && autoData ? 'auto' : 'info'; manualData = null; manualQ = '';
  renderDetail();
  $('dBody').scrollTop = 0;
  wrap.classList.add('open');
  schedulePoll();
}
$('dInApps').addEventListener('click', async () => {
  const ap = openJobData && openJobData.application;
  if (!ap) return;
  closeAll();
  go('apps');
  try { await openAppPanel(ap.id); } catch (err) { flash(S().failed(err.message)); }
});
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

// ---------------------------------------------------------------- 自动申请 view (phase 4 step ⑥)
let autoData = null, autoTimer = null;
function qPick(q, noOwn) {          // D65: a few recommended answers, best first, plus "write my own"
  const s = S(), sg = q.suggestion, name = `pick${q.id}`;
  const items = sg.candidates.map((c, i) => {
    const on = sg.best === i;
    return `<label${on ? ' class="on"' : ''}><input type="radio" name="${name}" data-v="${esc(c.answer)}"${on ? ' checked' : ''}>`
      + `<span><span class="a">${esc(c.answer)}</span>${on ? `<span class="tag t-green sm best">${esc(s.sgBest)}</span>` : ''}`
      + (c.meaning_zh ? `<span class="mean">${esc(s.sgMeaning)}${esc(c.meaning_zh)}</span>` : '')
      + (c.basis_zh ? `<span class="by">${esc(s.sgBasis)}${esc(c.basis_zh)}</span>` : '')
      + (c.warn_zh ? `<span class="warn">${esc(c.warn_zh)}</span>` : '') + '</span></label>';
  }).join('');
  if (noOwn) return `<div class="pick" data-ctl="pick">${items}</div>`;
  return `<div class="pick" data-ctl="pick">${items}<label class="own"><input type="radio" name="${name}" data-own>`
    + `<span><span class="a">${esc(s.sgOwn)}</span><span class="ownctl">${qControl(q, true)}</span></span></label></div>`;
}
function hasPick(q) { return !!(q.suggestion && (q.suggestion.candidates || []).length); }
function qControl(q, plain) {
  if (!plain && hasPick(q)) return qPick(q);
  const s = S(), o = q.options || [];
  // a short list of the form's own options with nothing recommended: the same cards, nothing picked yet
  if (!plain && o.length && o.length <= 12 && q.field_type !== 'multi_choice')
    return qPick({...q, suggestion: {best: null, candidates: o.map(x => ({answer: x}))}}, true);
  if (o.length && q.field_type === 'multi_choice')
    return `<div class="chips" data-ctl="multi">${o.map(x => `<button type="button" data-v="${esc(x)}">${esc(x)}</button>`).join('')}</div>`;
  if (o.length && o.length <= 4)
    return `<div class="ynbtns" data-ctl="one">${o.map(x => `<button type="button" data-v="${esc(x)}">${esc(x)}</button>`).join('')}</div>`;
  if (o.length)
    return `<select class="opts" data-ctl="select"><option value="">${esc(s.chooseOpt)}</option>${o.map(x => `<option value="${esc(x)}">${esc(x)}</option>`).join('')}</select>`;
  if (canPolish(q.field_type, o, q.sensitive)) return `<div class="own-text"><textarea class="opts" data-ctl="text" rows="${q.field_type === 'long_text' ? 5 : 2}" placeholder="${esc(s.kbYourAnswer)}"></textarea>`
    + `<div class="pl-slot"></div><div class="pl-btn"><button type="button" class="btn ai" data-q-polish>${esc(s.plAsk)}</button></div></div>`;
  return `<input type="text" class="opts" data-ctl="text" placeholder="${esc(s.kbYourAnswer)}">`;
}
function qValue(box) {
  let c = box.querySelector('[data-ctl]');
  if (!c) return '';
  if (c.dataset.ctl === 'pick') {
    const r = c.querySelector('input[type=radio]:checked');
    if (!r) return '';
    if (!r.hasAttribute('data-own')) return r.dataset.v;
    c = r.closest('label').querySelector('.ownctl [data-ctl]');
    if (!c) return '';
  }
  if (c.dataset.ctl === 'multi') return [...c.querySelectorAll('button.on')].map(b => b.dataset.v).join('; ');
  if (c.dataset.ctl === 'one') { const b = c.querySelector('button.on'); return b ? b.dataset.v : ''; }
  return c.value.trim();
}
function qFrom(q) {
  const s = S(), cos = [...new Set(q.apps.map(a => a.company))];
  if (cos.length === 1) return s.kbFromOne(cos[0], q.apps.length, [...new Set(q.apps.map(a => a.title))].join(s.listSep));
  return s.kbFromMany(cos.join(s.listSep), q.apps.length);
}
function qBox(q, company) {          // company: the job panel's company; none on the 知识库 page
  const s = S(), inPanel = !!company, co = company || q.one_company;
  const notes = inPanel ? [] : [qFrom(q)];
  if (q.field_type === 'multi_choice' && (q.options || []).length) notes.push(s.anyOpts);
  if (q.sensitive) notes.push(s.sensitiveNote);
  if (inPanel && q.apps.length > 1) notes.push(s.alsoAsk(q.apps.length - 1));
  const scope = co ? `<select class="scope" data-scope><option value="all"${q.company_default ? '' : ' selected'}>${esc(s.kbScopeAll)}</option>`
    + `<option value="company"${q.company_default ? ' selected' : ''}>${esc(s.kbScopeCo(co))}</option></select>` : '';
  const btn = inPanel ? '' : `<button class="btn primary" data-q-save>${esc(s.kbSaveContinue)}</button>`;
  const tag = q.sensitive ? `<span class="tag t-red sm">${esc(s.kbSensitive)}</span>` : '';
  const sec = q.section ? `<span class="sec">${esc(s.kbSection)}<b>${esc(q.section)}</b></span>` : '';
  const sg = q.suggestion, pick = hasPick(q);
  const zh = sg && sg.explain_zh ? `<p class="zh"><span class="lbl">${esc(s.sgWhat)}</span>${esc(sg.explain_zh)}</p>` : '';
  const hint = sg && sg.personal ? `<p class="hint small">${esc(s.sgPersonal)}</p>`
    : sg && !pick ? `<p class="hint small">${esc(s.sgUnknown)}</p>` : '';
  const a0 = (q.apps || [])[0] || {};
  return `<div class="ask" data-q="${q.id}" data-q-text="${esc(q.question)}" data-q-co="${esc(co || a0.company || '')}" data-q-title="${esc((q.apps || []).length === 1 ? a0.title || '' : '')}">${sec}<p class="q">${tag}${esc(q.question)}</p>`
    + (notes.length ? `<p class="from small">${esc(notes.join(' · '))}</p>` : '')
    + qDesc(q.description) + zh + hint
    + (pick || ((q.options || []).length && (q.options || []).length <= 12 && q.field_type !== 'multi_choice')
      ? `${qControl(q)}<div class="ctl foot">${scope}${btn}</div>` : `<div class="ctl">${qControl(q)}${scope}${btn}</div>`)
    + (co && q.company_default ? `<p class="hint small">${esc(s.companyDefault)}</p>` : '') + '</div>';
}
function qDesc(d) {                 // the form's own explanation of the question; a long one cut to 3 lines
  if (!d) return '';
  const s = S(), long = d.length > DESC_LONG;
  return `<div class="desc${long ? ' clamp' : ''}"><span class="lbl">${esc(s.kbOnForm)}</span><div class="txt">${esc(d)}</div>`
    + (long ? `<a href="#" class="link showall" data-desc-more>${esc(s.kbShowAll)}</a>` : '') + '</div>';
}
const DESC_LONG = 600;
document.addEventListener('click', e => {
  const a = e.target.closest('[data-desc-more]');
  if (!a) return;
  e.preventDefault();
  const box = a.closest('.desc'), open = box.classList.toggle('clamp');
  a.textContent = open ? S().kbShowAll : S().kbShowLess;
});
function qBusy(root) {               // the user is answering: do not redraw under them
  return [...root.querySelectorAll('[data-q]')].some(b => b.dataset.touched || (!b.querySelector('[data-ctl=pick]') && qValue(b)));
}
document.addEventListener('change', e => {
  const g = e.target.closest('.pick');
  if (!g) return;
  g.querySelectorAll(':scope > label').forEach(l => l.classList.toggle('on', l.querySelector(':scope > input').checked));
  const box = g.closest('[data-q]');
  if (box) box.dataset.touched = '1';
});
document.addEventListener('input', e => { const box = e.target.closest('[data-q]'); if (box) box.dataset.touched = '1'; });
document.addEventListener('click', async e => {     // D74: "polish with AI" under the user's own text, wherever the question shows
  const own = e.target.closest('.own-text'), b = e.target.closest('[data-q-polish],[data-pl-again],[data-pl-use],[data-pl-keep]');
  if (!own || !b) return;
  e.preventDefault(); e.stopPropagation();
  const s = S(), card = own.closest('[data-q]'), ta = own.querySelector('textarea'), slot = own.querySelector('.pl-slot');
  const lab = own.closest('label'), radio = lab && lab.querySelector('input[type=radio]');
  if (radio) radio.checked = true;
  if (card) card.dataset.touched = '1';
  if (b.matches('[data-pl-use]')) { ta.value = own._polish.text; slot.innerHTML = ''; own._polish = null; ta.focus(); return; }
  if (b.matches('[data-pl-keep]')) { slot.innerHTML = ''; own._polish = null; return; }
  if (!ta.value.trim()) { flash(s.plEmpty); ta.focus(); return; }
  slot.innerHTML = polishBox({busy: true});
  try {
    own._polish = await askPolish(card ? card.dataset.qText : '', ta.value, card && card.dataset.qCo, card && card.dataset.qTitle);
    slot.innerHTML = polishBox(own._polish);
  } catch (err) { slot.innerHTML = ''; flash(s.failed(err.message)); }
}, true);
document.addEventListener('click', e => {
  const b = e.target.closest('.ynbtns button, .chips button');
  if (!b) return;
  if (b.parentElement.classList.contains('ynbtns')) b.parentElement.querySelectorAll('button').forEach(x => { if (x !== b) x.classList.remove('on'); });
  b.classList.toggle('on');
});

function shotHtml(url, caption) {
  return `<a class="shotimg" href="${esc(url)}" target="_blank" rel="noopener"><img src="${esc(url)}" alt=""><span>${esc(caption)}</span></a>`;
}
function lookRow(x, letterUrl) {
  const s = S();
  const tag = x.sensitive ? `<span class="tag t-red sm">${esc(s.kbSensitive)}</span>` : '';
  const val = x.source === 'cover_letter' ? `<a class="link" href="${esc(letterUrl)}" target="_blank" rel="noopener">${esc(s.preview)} PDF</a>`
    : `<span class="ans">${esc(x.answer)}</span>`;
  const why = x.source === 'cover_letter' ? s.whyLetter : x.source === 'page_filled' ? s.whyPage
    : x.source === 'kb_semantic' ? (x.kb_answer ? s.whySemantic(x.kb_answer) : s.whySemanticSame) : '';
  return `<div class="row"><span>${tag}${esc(x.question)}</span><span>${val}<span class="src">${esc(s.src[x.source] || x.source)}</span></span>`
    + (why ? `<span class="why small">${esc(why)}</span>` : '') + '</div>';
}
function renderAuto() {
  const a = autoData, s = S(), j = openJobData, st = a.state;
  const letterUrl = `/api/jobs/${encodeURIComponent(j.id)}/file/cover_letter.pdf`;
  const li = (cls, title, sub) => `<li class="${cls}"><b>${esc(title)}</b>${sub ? `<div class="small">${sub}</div>` : ''}</li>`;
  const ag = a.agent || {};
  let h = `<button class="link back" data-back>${esc(s.back)}</button>`;
  if (['idle', 'queued'].includes(st)) {
    const notes = [ag.paused ? s.pausedNote : '', !ag.scheduler ? s.noScheduler : '', a.stopped ? s.stoppedNote : ''].filter(Boolean);
    if (notes.length) h += `<p class="small" style="margin:8px 0 0;color:var(--err)">${esc(notes.join(' '))}</p>`;
  }
  if (st === 'unsupported') {
    h += `<h4>${esc(s.autoTitle)}</h4><p>${esc(s.unsupportedText(a.ats))}</p>`;
  } else if (st === 'idle') {
    const v = a.fill_visible;
    h += `<h4>${esc(s.autoTitle)}</h4><p>${esc(s.autoIntro)}</p><h4>${esc(s.whileFill)}</h4>`
      + `<label class="radio"><input type="radio" name="autoVis" value="1"${v ? ' checked' : ''}><span><b>${esc(s.watch)}${v ? esc(s.dflt) : ''}</b><div class="small">${esc(s.watchD)}</div></span></label>`
      + `<label class="radio"><input type="radio" name="autoVis" value="0"${v ? '' : ' checked'}><span><b>${esc(s.bg)}${v ? '' : esc(s.dflt)}</b><div class="small">${esc(s.bgD)}</div></span></label>`
      + (a.queue ? `<p class="small">${esc(s.inLine(a.queue.position))}</p>` : '');
  } else {
    const steps = [];
    steps.push(li('done', s.stepResume, esc(s.resumeIs(a.resume ? label(a.resume) : '—'))));
    const p = a.progress || {};
    if (st === 'preparing' && ['start', 'cover_letter'].includes(p.step) && !a.has_letter) steps.push(li('now', s.stepLetter, esc(s.letterWriting)));
    else if (a.has_letter) {
      const l = a.letter || {problems: []};
      const t = l.problems && l.problems.length ? `<span class="errc">${esc(s.letterLook(l.problems.join('; ')))}</span>` : esc(s.letterOk);
      steps.push(li('done', s.stepLetter, `${t} · <a class="link" href="${esc(letterUrl)}" target="_blank" rel="noopener">${esc(s.preview)}</a>`));
    } else steps.push(li('', s.stepLetter, esc(s.letterNone)));
    const shotLink = a.screenshots.length ? ` · <a class="link" href="${esc(a.screenshots[a.screenshots.length - 1])}" target="_blank" rel="noopener">${esc(s.shot)}</a>` : '';
    if (st === 'queued') steps.push(li('', s.stepFill, esc(ag.paused ? s.waitPaused : s.waitTurn(a.queue && a.queue.position))));
    else if (st === 'preparing') {
      const t = p.step === 'fill' ? s.prog.fill(p.done, p.total) : p.step === 'answers' ? s.prog.answers(p.total) : (s.prog[p.step] || s.prog.start);
      const watching = a.request && a.request.visible !== null && a.request.visible !== undefined ? a.request.visible : a.fill_visible;
      steps.push(li('now', s.stepFill, esc(t + (watching && ['open', 'answers', 'fill'].includes(p.step) ? ' ' + s.progWatch : ''))));
    } else if (st === 'needs_takeover') {
      const tk = a.takeover || {};
      steps.push(li('err', s.stepFillStop, esc(s.takeoverWhy[tk.code] || s.takeoverWhy.other) + (tk.detail ? `<br><span class="small">${esc(tk.detail)}</span>` : '')));
    } else steps.push(li('done', s.stepFill, esc(s.fillCounts(a.counts)) + shotLink));
    if (st === 'needs_answer') {
      steps.push(`<li class="now"><b>${esc(s.stepAskN(a.questions.length))}</b><div class="small" style="margin-bottom:8px">${esc(s.askHint)}</div>`
        + a.questions.map(q => qBox(q, j.company)).join('') + '</li>');
    } else if (st === 'ready') steps.push(li('done', s.stepAsk, esc(s.askNone)));
    else steps.push(li('', s.stepAsk, esc(s.askOnly)));
    steps.push(st === 'ready' ? li('now', s.stepSubmit, esc(s.submitNow)) : li('', s.stepSubmit, esc(s.submitNo)));
    h += `<ol class="steps" style="margin-top:12px">${steps.join('')}</ol>`;
    if (st === 'needs_takeover') {
      if (a.screenshots.length) h += shotHtml(a.screenshots[a.screenshots.length - 1], s.stopShot);
      h += `<p class="small">${esc(s.takeoverNote)}</p>`;
    }
    if (st === 'ready') {
      if (a.look.length) h += `<h4>${esc(s.lookT)} <span class="small">${a.look.length}</span></h4><div class="list look">${a.look.map(x => lookRow(x, letterUrl)).join('')}</div>`;
      if (a.rest.length) h += `<details class="closed" style="margin-top:8px"><summary>${esc(s.restSum(a.rest.length))}</summary><div class="list">`
        + a.rest.map(x => `<div class="row kv"><span class="small">${esc(x.question)}</span><span>${esc(x.file ? (s.fileName[x.file] || x.file) : x.answer)}</span></div>`).join('')
        + '</div></details>';
      if (a.screenshots.length) h += `<h4>${esc(s.shotTitle)}</h4>` + a.screenshots.map((u, i) => shotHtml(u, s.filledShot(i + 1, a.screenshots.length))).join('');
    }
  }
  $('dBody').innerHTML = h;
  const manual = `<button class="link" style="margin-left:auto" data-auto-act="manual">${esc(s.toManual)}</button>`;
  const asked = a.request && st === 'queued';
  $('dFootAuto').innerHTML = {
    unsupported: `<button class="btn primary grow" data-auto-act="manual">${esc(s.manualApply)}</button>`,
    idle: `<button class="btn primary grow" data-auto-act="start">${esc(s.startNow)}</button>${manual}`,
    queued: `<button class="btn primary grow" data-auto-act="start"${asked ? ' disabled' : ''}>${esc(asked ? s.startFirst : s.startNow)}</button>${manual}`,
    preparing: `<button class="btn primary grow" disabled>${esc(s.filling)}</button>`,
    needs_answer: `<button class="btn primary grow" data-auto-act="answers">${esc(s.saveAll)}</button>${manual}`,
    needs_takeover: `<button class="btn primary grow" data-auto-act="manual">${esc(s.manualApply)}</button><button class="btn grow" data-auto-act="start">${esc(s.retry)}</button>`,
    ready: `<button class="btn primary grow" data-auto-act="approve">${esc(s.toApprove)}</button><button class="btn grow" data-auto-act="start">${esc(s.refill)}</button>`
      + `<button class="link" data-auto-act="manual">${esc(s.manualApply)}</button>`,
  }[st] || '';
}
async function loadAuto() {
  if (!openJobData) return;
  const id = openJobData.id;
  const d = await api(`/api/jobs/${encodeURIComponent(id)}/auto`).catch(() => null);
  if (!d || !openJobData || openJobData.id !== id) return;
  const was = autoData && autoData.state;
  autoData = d;
  if (!(jobView === 'auto' && qBusy($('dBody')))) renderDetail();
  if (was && was !== d.state) refresh(false);        // the lists and 今天 show the new state too
}
function schedulePoll() {
  clearTimeout(autoTimer);
  if (!wrap.classList.contains('open') || !autoData || !['queued', 'preparing'].includes(autoData.state)) return;
  autoTimer = setTimeout(async () => { await loadAuto(); schedulePoll(); }, 3000);
}
$('dAuto').addEventListener('click', () => { jobView = 'auto'; renderDetail(); $('dBody').scrollTop = 0; schedulePoll(); });
$('dFootAuto').addEventListener('click', async e => {
  const b = e.target.closest('[data-auto-act]');
  if (!b || !openJobData) return;
  const s = S(), id = openJobData.id, act = b.dataset.autoAct;
  if (act === 'manual') { $('dManual').click(); return; }
  if (act === 'approve') { closeAll(); go('approve'); return; }
  try {
    if (act === 'start') {
      const r = document.querySelector('input[name=autoVis]:checked');
      autoData = await post(`/api/jobs/${encodeURIComponent(id)}/auto/start`, {visible: r ? r.value === '1' : null});
    } else if (act === 'answers') {
      const answers = [...$('dBody').querySelectorAll('[data-q]')].map(box => {
        const sc = box.querySelector('[data-scope]');
        return {id: Number(box.dataset.q), answer: qValue(box), scope: sc ? sc.value : 'all'};
      }).filter(x => x.answer);
      if (!answers.length) { flash(s.answerSome); return; }
      const r = await post(`/api/applications/${encodeURIComponent(autoData.application_id)}/answers`, {answers});
      if (r.left) flash(s.leftN(r.left));
      autoData = null;
      await loadAuto();
    }
    if (autoData) renderDetail();
    refresh(true);
    schedulePoll();
  } catch (err) { flash(s.failed(err.message)); }
});

// ---------------------------------------------------------------- pause / resume / quit
let refreshTimer = null, refreshFast = false;
async function agentAct(path) {
  const info = await post(path);
  status.agent = info;
  renderStatus();
  return info;
}
$('pauseBtn').addEventListener('click', async e => {
  e.stopPropagation();
  const menu = $('pauseMenu');
  if (status.agent && status.agent.paused) {
    try { await agentAct('/api/agent/resume'); refresh(true); } catch (err) { flash(S().failed(err.message)); }
    return;
  }
  menu.hidden = !menu.hidden;
  $('pauseBtn').setAttribute('aria-expanded', String(!menu.hidden));
});
document.addEventListener('click', e => {
  if (!e.target.closest('.pausebtn')) { $('pauseMenu').hidden = true; $('pauseBtn').setAttribute('aria-expanded', 'false'); }
});
$('doPause').addEventListener('click', async () => {
  $('pauseMenu').hidden = true;
  try { await agentAct('/api/agent/pause'); } catch (err) { flash(S().failed(err.message)); }
});
$('doQuit').addEventListener('click', async () => {
  $('pauseMenu').hidden = true;
  if (!confirm(S().quitConfirm)) return;
  try {
    await post('/api/agent/quit');
    clearInterval(refreshTimer); refreshTimer = null; clearTimeout(autoTimer);
    closeAll();
    document.querySelector('main').hidden = true;
    $('quitPage').hidden = false;
    $('status').textContent = S().quitDone;
  } catch (err) { flash(S().failed(err.message)); }
});
document.addEventListener('click', async e => {
  try {
    if (e.target.closest('[data-resume]')) { await agentAct('/api/agent/resume'); refresh(true); }
    if (e.target.closest('[data-prepare-on]')) { await agentAct('/api/agent/prepare-on'); refresh(true); }
    const aj = e.target.closest('[data-auto-job]');
    if (aj) openJob(aj.dataset.autoJob, 'auto');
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
  } else if (a.status === 'ready') {
    lines.push(esc(a.approval === 'approved' ? s.filledApproved(md(a.prepared_at)) : s.filledCard(md(a.prepared_at))));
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
    const waiting = cards.filter(a => a.approval !== 'approved').length;
    const go = key === 'filled' && cards.length ? `<button class="btn primary sm col-go" data-filled-go>${esc(s.filledGo(waiting))}</button>` : '';
    return `<div class="col"><h3>${esc(s.col[key])} <span class="small">${cards.length}</span></h3>${go}`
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
function askHtml(p) {               // a question to answer early (no application waiting on it yet)
  const s = S();
  const tag = p.sensitive ? `<span class="tag t-red sm">${esc(s.kbSensitive)}</span>` : '';
  return `<div class="ask" data-pending="${p.id}"><p class="q">${tag}${esc(p.question)}</p>`
    + `<p class="from small">${esc(p.sensitive ? s.kbSensitiveNote : s.kbEarlyNote)}</p>`
    + `<div class="ctl"><input type="text" placeholder="${esc(s.kbYourAnswer)}"><button class="btn primary" data-kb-answer>${esc(s.kbSave)}</button>`
    + `<button class="btn" data-kb-later>${esc(s.kbLater)}</button></div></div>`;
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
  // grouped: the same question from several applications once, with the form's own options;
  // questions with recommended answers first (D65), then the ones only the user can answer
  const qList = qs => qs.slice(0, 8).map(q => qBox(q)).join('') + (qs.length > 8 ? `<details class="closed"><summary>${esc(s.kbMore(qs.length - 8))}</summary>`
    + `<div style="padding:8px">${qs.slice(8).map(q => qBox(q)).join('')}</div></details>` : '');
  const picks = apps.filter(hasPick), own = apps.filter(q => !hasPick(q));
  const easy = picks.filter(q => !q.sensitive && q.suggestion.best !== null && q.suggestion.best !== undefined && !q.suggestion.personal);
  const head = (t, h) => `<div class="grouphead"><h4>${esc(t)}</h4><p class="small">${esc(h)}</p></div>`;
  $('kbFromApps').innerHTML = !apps.length ? `<div class="empty-row list">${esc(s.kbNoAsk)}</div>`
    : (picks.length ? head(s.sgGroupPick, s.sgGroupPickHint)
      + (easy.length > 1 ? `<div class="allok"><span class="small">${esc(s.sgAcceptAll(easy.length))}</span>`
        + `<button class="btn" data-accept-best="${easy.map(q => q.id).join(',')}">${esc(s.sgAcceptBtn(easy.length))}</button></div>` : '')
      + qList(picks) : '')
    + (own.length ? (picks.length ? head(s.sgGroupOwn, s.sgGroupOwnHint) : '') + qList(own) : '');
  $('kbEarlyBox').hidden = !early.length;
  $('kbEarlySum').textContent = s.kbEarlySum(early.length);
  $('kbEarly').innerHTML = early.map(askHtml).join('');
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
    const ab = e.target.closest('[data-accept-best]');
    if (ab) {
      const ids = ab.dataset.acceptBest.split(',').map(Number);
      if (!confirm(s.sgConfirmAll(ids.length))) return;
      await post('/api/kb/pending/accept-best', {ids});
      await reloadKb(); refresh(false); return;
    }
    const qb = e.target.closest('[data-q]');
    if (qb && e.target.closest('[data-q-save]')) {
      const answer = qValue(qb);
      if (!answer) { flash(s.sgPickFirst); (qb.querySelector('input:not([type=radio]), select') || qb).focus(); return; }
      const sc = qb.querySelector('[data-scope]');
      await post(`/api/kb/pending/${qb.dataset.q}/answer`, {answer, scope: sc ? sc.value : 'all'});
      await reloadKb(); refresh(false); return;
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
  if (e.target.closest('[data-filled-go]')) { go('approve'); return; }
  const card = e.target.closest('.card[data-app]');
  if (!card) return;
  const a = appsData && appsData.active.find(x => x.id === card.dataset.app);
  if (a && a.status === 'ready') approveOne(a.id);
  else openAppPanel(card.dataset.app);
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
  const busy = id => { const el = $(id); return el.contains(document.activeElement) || qBusy(el)
    || [...el.querySelectorAll('input')].some(i => i.value && !i.defaultValue) || [...el.querySelectorAll('select')].some(x => x.dataset.touched); };
  if (force || !busy('pendingList')) renderApps();
  if (force || (kbEditing === null && !busy('kb'))) renderKb();
  if (wrap.classList.contains('open') && !(jobView === 'auto' && busy('dBody'))) renderDetail();
  if (awrap.classList.contains('open')) renderAppDetail();
  if ($('rvWrap').classList.contains('open') && (force || !busy('rvBody'))) renderReview();
  if ($('approve').classList.contains('on')) renderApprove();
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
  // D81: every few seconds while the agent is filling a form, so its state shows right away; else every 2 minutes
  const fast = !!(status && status.agent && status.agent.filling);
  if (refreshTimer !== null && fast !== refreshFast) {
    clearInterval(refreshTimer);
    refreshFast = fast;
    refreshTimer = setInterval(() => refresh(false), fast ? 5000 : 120000);
  }
}

// ---------------------------------------------------------------- batch approve (D69)
let apData = null, apTimer = null;
const apOff = new Set(), apOpen = new Set(), apFull = new Set();
let apFocus = null;            // the one application opened from the Filled column (D76)
let apEditing = null;          // {id, val, kb}: the one answer being changed on the approve page (D73)
function approveOne(id) {
  apFocus = id;
  apOpen.add(id);
  closeAll();
  go('approve');
}
async function loadApprove() {
  let got;
  try { got = await api('/api/approve'); } catch (err) {
    // the agent may be restarting: say so instead of leaving an empty frame, and try again (no silent stop)
    clearTimeout(apTimer);
    if ($('approve').classList.contains('on')) {
      if (!apData) {
        $('apBar').hidden = $('apFoot').hidden = true;
        $('apList').innerHTML = `<div class="ap-empty">${esc(S().apOffline)}</div>`;
      } else flash(S().apOffline);
      apTimer = setTimeout(loadApprove, 5000);
    }
    return;
  }
  apData = got;
  if (apFocus && !apFocus.startsWith('done:')) {                       // tick only that one, once per click
    apData.items.forEach(it => { if (it.application_id !== apFocus) apOff.add(it.application_id); else apOff.delete(it.application_id); });
    apFocus = 'done:' + apFocus;
  }
  if (apEditing && !apEditAnswer(apEditing.id)) apEditing = null;      // that application left the list
  if (!apEditing || !$('apList').contains(document.activeElement)) renderApprove();   // don't redraw under your typing
  clearTimeout(apTimer);
  if ($('approve').classList.contains('on') && (apData.recent.some(r => r.state === 'queued' || r.state === 'submitting')
      || (apData.by_hand || []).some(h => ['queued', 'filling', 'waiting'].includes(h.handoff))))
    apTimer = setTimeout(loadApprove, 5000);
}
function apChips(it) {
  const s = S(), c = [`<span class="tag sm">${esc(it.job_type === 'intern' ? s.apIntern : s.apGrad)}</span>`];
  if (it.tailored.length) c.push(`<span class="tag t-purple sm">${esc(s.apTailor(it.tailored.length))}</span>`);
  if (it.letter) c.push(`<span class="tag t-blue sm">${esc(s.apLetter)}</span>`);
  if (it.written.length) c.push(`<span class="tag t-purple sm">${esc(s.apWritten(it.written.length))}</span>`);
  if (it.sensitive.length) c.push(`<span class="tag sm">${esc(s.apSens(it.sensitive.length))}</span>`);
  if (it.blank) c.push(`<span class="tag sm">${esc(s.apBlank(it.blank))}</span>`);
  if (it.approval === 'void') c.push(`<span class="tag t-red sm">${esc(s.apVoid)}</span>`);
  return c.join('');
}
function apBody(it) {
  const s = S(), id = it.application_id, h = [];
  const file = n => `/api/jobs/${encodeURIComponent(it.job_id)}/file/${n}`;
  if (it.tailored.length) h.push(`<h4>${esc(s.apTailorT(it.tailored.length))} <span class="small">${esc(s.apTailorHint)}</span></h4><ul>`
    + it.tailored.map(x => `<li>${esc(x)}</li>`).join('') + '</ul>');
  if (it.written.length) h.push(`<h4>${esc(s.apWrittenT(it.written.length))}</h4>` + it.written.map((x, i) => {
    const key = id + ':' + i, full = apFull.has(key);
    return `<div class="qa2${full ? '' : ' clip'}"><div class="qq">${esc(x.question)}</div><div class="aa">${esc(x.answer)}</div>`
      + (full ? '' : `<button class="link small" data-ap-full="${esc(key)}">${esc(s.apShowAll)}</button>`) + '</div>';
  }).join(''));
  if (it.sensitive.length) h.push(`<h4>${esc(s.apSensT(it.sensitive.length))}</h4><ul>` + it.sensitive.map(x =>
    `<li>${esc(x.question)} → <b>${esc(x.answer)}</b>${x.kb_id ? ` <span class="small">${esc(s.apKb(x.kb_id))}</span>` : ''}</li>`).join('') + '</ul>');
  if (it.answers && it.answers.length) h.push(`<h4>${esc(s.apAllT)} <span class="small">${esc(s.apAllHint(it.answers.length))}</span></h4>`
    + `<div class="all-a">${it.answers.map(apAnswerRow).join('')}</div>`);
  const links = [`<a href="${file('resume.pdf')}" target="_blank" rel="noopener">${esc(s.apResume)}</a>`];
  if (it.letter) links.push(`<a href="${file('cover_letter.pdf')}" target="_blank" rel="noopener">${esc(s.apLetterPdf)}</a>`);
  if (it.screenshots) links.push(`<a href="/api/applications/${encodeURIComponent(id)}/screenshots/${it.screenshots - 1}" target="_blank" rel="noopener">${esc(s.apShot)}</a>`);
  links.push(`<button data-auto-job="${esc(it.job_id)}">${esc(s.apEdit)}</button>`);
  h.push(`<div class="links">${links.join('')}</div>`);
  return `<div class="ap-body">${h.join('')}</div>`;
}
function canPolish(kind, options, sensitive) { return !sensitive && !(options || []).length && (kind === 'text' || kind === 'long_text'); }
function polishBox(p) {              // D74: the AI's rewrite next to the user's own text; nothing replaced until "use this"
  const s = S();
  if (p.busy) return `<div class="polish"><div class="h small">${esc(s.plBusy)}</div></div>`;
  const t = (p.segments || [[p.text, false]]).map(([x, c]) => c ? `<ins>${esc(x)}</ins>` : esc(x)).join('');
  return `<div class="polish"><div class="h"><span class="tag t-purple sm">${esc(s.plAfter)}</span><span class="small">${esc(s.plNote)}</span></div>`
    + `<div class="t">${t}</div>` + (p.hint_zh ? `<div class="small pl-hint">${esc(s.plHint)}${esc(p.hint_zh)}</div>` : '')
    + `<div class="row"><button type="button" class="btn primary" data-pl-use>${esc(s.plUse)}</button><button type="button" class="btn" data-pl-again>${esc(s.plAgain)}</button>`
    + `<button type="button" class="btn" data-pl-keep>${esc(s.plKeep)}</button></div></div>`;
}
async function askPolish(question, text, company, title) {
  return post('/api/polish', {question, text, company: company || null, title: title || null});
}
function apEditItem(id) {
  for (const it of (apData ? apData.items : [])) if ((it.answers || []).some(a => a.id === id)) return it;
  return null;
}
function apAnswerText(a) {
  const s = S();
  if (a.kind === 'file') return `<span class="small">${esc(a.answer || s.apFileA)}</span>`;
  if (a.answer == null || a.answer === '' || (Array.isArray(a.answer) && !a.answer.length)) return `<span class="small">${esc(s.apBlankA)}</span>`;
  return esc(Array.isArray(a.answer) ? a.answer.join(', ') : a.answer);
}
function apAnswerRow(a) {
  const s = S(), tag = a.source === 'user' ? ` <span class="tag t-green sm">${esc(s.apMine)}</span>`
    : a.source === 'generated' ? ` <span class="tag t-purple sm">${esc(s.apByAgent)}</span>` : '';
  if (apEditing && apEditing.id === a.id) return `<div class="r edit"><span class="q">${esc(a.question)}</span><div>${apEditor(a)}</div></div>`;
  const chg = a.editable ? ` <button class="chg" data-ae-open="${a.id}">${esc(s.apChg)}</button>` : '';
  return `<div class="r${a.source === 'generated' ? ' agent' : ''}"><span class="q">${esc(a.question)}</span><span class="a">${apAnswerText(a)}${tag}${chg}</span></div>`;
}
function apEditor(a) {
  const s = S(), v = apEditing.val, name = 'ae' + a.id;
  let field;
  if ((a.kind === 'choice' || a.kind === 'checkbox') && a.options.length) {
    field = `<div class="pick">` + a.options.map(o => `<label class="${v === o ? 'on' : ''}"><input type="radio" name="${name}" data-ae-val value="${esc(o)}"${v === o ? ' checked' : ''}><span><span class="a">${esc(o)}</span></span></label>`).join('') + '</div>';
  } else if (a.kind === 'multi_choice' && a.options.length) {
    field = `<div class="pick">` + a.options.map(o => { const on = v.includes(o);
      return `<label class="${on ? 'on' : ''}"><input type="checkbox" data-ae-multi value="${esc(o)}"${on ? ' checked' : ''}><span><span class="a">${esc(o)}</span></span></label>`; }).join('') + '</div>';
  } else {
    const long = a.kind === 'long_text' || String(v).length > 80;
    field = long ? `<textarea class="ae-text" rows="6" data-ae-val>${esc(v)}</textarea>`
      : `<input class="ae-text" type="text" data-ae-val value="${esc(v)}">`;
  }
  const ai = canPolish(a.kind, a.options, a.sensitive);
  return field + (ai && apEditing.polish ? polishBox(apEditing.polish) : '')
    + `<label class="small ae-kb"><input type="checkbox" data-ae-kb${apEditing.kb ? ' checked' : ''}> ${esc(s.apSaveKb)}</label>`
    + `<div class="ae-btns"><button class="btn primary" data-ae-save>${esc(s.apSave)}</button><button class="btn" data-ae-cancel>${esc(s.apCancel)}</button>`
    + (ai ? `<span class="grow"></span><button class="btn ai" data-ae-polish${apEditing.polish && apEditing.polish.busy ? ' disabled' : ''}>${esc(s.plAsk)}</button>` : '') + '</div>';
}
function apEditAnswer(id) {
  for (const it of (apData ? apData.items : [])) for (const a of (it.answers || [])) if (a.id === id) return a;
  return null;
}
function apRecentRow(r) {
  const s = S();
  const st = {queued: [esc(s.apQueued(r.position)), ''], by_hand: [esc(s.apByHand), ''], submitting: [esc(s.apSubmitting), ''],
    submitted: [esc(s.apSubmitted(whenShort(r.submitted_at))), 'okc'], dry_run: [esc(s.apDryRun), ''],
    stopped: [esc(s.apStopped), 'errc'], refused: [esc(s.apRefused), 'errc']}[r.state] || [esc(r.state), ''];
  const mark = {submitted: '<span class="okc">✓</span>', submitting: '<span>●</span>', stopped: '<span class="errc">!</span>', refused: '<span class="errc">!</span>'}[r.state] || '<span></span>';
  const why = r.state === 'stopped' && r.reason ? `<div class="small errc" style="margin-top:4px">${esc(r.reason)}</div>` : '';
  const act = r.state === 'stopped' ? `<button class="more" data-auto-job="${esc(r.job_id)}">${esc(s.apSeeIt)}</button>` : `<span class="st ${st[1]}">${st[0]}</span>`;
  return `<div class="ap"><div class="ap-row">${mark}<div><div class="name">${esc(r.company)} · <span class="title">${esc(r.title)}</span></div>`
    + (r.state === 'stopped' ? `<div class="small errc" style="margin-top:4px">${st[0]}</div>` : '') + `${why}</div><div class="meta">${act}</div></div></div>`;
}
function apHandRow(h) {
  const s = S(), id = esc(h.application_id), sub = [h.ats ? h.ats[0].toUpperCase() + h.ats.slice(1) : '', h.score ? s.apScore(Math.round(h.score)) : '']
    .filter(Boolean).join(' · ');
  let mark = '<span></span>', line = '', act = '';
  if (h.handoff === 'submitted') {
    mark = '<span class="okc">✓</span>'; act = `<span class="st okc">${esc(s.apHandDone(whenShort(h.submitted_at)))}</span>`;
  } else if (h.handoff === 'waiting') {
    mark = '<span>●</span>';
    line = `<div class="small" style="margin-top:4px"><b>${esc(s.apHandWaiting)}</b> ${esc(s.apHandWaitingSub)}</div>`;
    act = `<button class="more" data-hand-again="${id}">${esc(s.apHandAgain)}</button><button class="more" data-hand-cancel="${id}">${esc(s.apHandCancel)}</button>`;
  } else if (h.handoff === 'filling') {
    mark = '<span>●</span>'; act = `<span class="st">${esc(s.apHandFilling)}</span>`;
  } else if (h.handoff === 'queued') {
    mark = '<span>●</span>'; act = `<span class="st">${esc(s.apHandQueued(h.position || 1))}</span><button class="more" data-hand-cancel="${id}">${esc(s.apHandCancel)}</button>`;
  } else {
    const note = h.handoff === 'stopped' ? `<span class="errc">${esc(s.apHandStopped + (h.reason || ''))}</span>`
      : h.handoff === 'refused' ? `<span class="errc">${esc(s.apHandRefused + (h.reason || ''))}</span>`
      : h.handoff === 'closed' ? esc(s.apHandClosed) : h.blocked_before ? esc(s.apHandBlocked) : '';
    line = note ? `<div class="small" style="margin-top:4px">${note}</div>` : '';
    act = `<button class="btn primary" data-hand-open="${id}">${esc(s.apHandOpen)}</button>`;
  }
  return `<div class="ap" data-hand="${id}"><div class="ap-row">${mark}<div><div class="name">${esc(h.company)} · <span class="title">${esc(h.title)}</span></div>`
    + `<div class="small" style="margin-top:4px;color:var(--text-2)">${esc(sub)}</div>${line}</div><div class="meta">${act}</div></div></div>`;
}
function renderApprove() {
  if (!apData) return;
  const hands = apData.by_hand || [];
  $('apHandBlock').hidden = !hands.length;
  $('apHandCount').textContent = hands.filter(h => h.handoff !== 'submitted').length ? S().apHandN(hands.filter(h => h.handoff !== 'submitted').length) : '';
  $('apHand').innerHTML = hands.map(apHandRow).join('');
  const s = S(), items = apData.items.filter(it => it.approval !== 'approved');
  $('apDry').hidden = !apData.dry_run;
  $('apCount').textContent = items.length ? String(items.length) : '';
  $('apRecentBlock').hidden = !apData.recent.length;
  $('apRecent').innerHTML = apData.recent.map(apRecentRow).join('');
  $('apBar').hidden = $('apFoot').hidden = !items.length;
  if (!items.length) { $('apList').innerHTML = `<div class="ap-empty">${esc(s.apNone)}</div>`; return; }
  $('apMix').textContent = s.apMix(items.length, items.filter(x => x.job_type === 'intern').length, items.filter(x => x.job_type !== 'intern').length);
  $('apList').innerHTML = items.map(it => {
    const id = it.application_id, on = !apOff.has(id), open = apOpen.has(id);
    return `<div class="ap${on ? '' : ' off'}" data-ap="${esc(id)}"><div class="ap-row"><input type="checkbox" data-ap-pick${on ? ' checked' : ''}>`
      + `<div><div class="name">${esc(it.company)} · <span class="title">${esc(it.title)}</span></div><div class="chips">${apChips(it)}</div></div>`
      + `<div class="meta"><span class="score">${esc(s.apScore(it.score || 0))}</span><button class="more" data-ap-open>${esc(open ? s.apLess : s.apMore)}</button></div></div>`
      + (open ? apBody(it) : '') + '</div>';
  }).join('');
  apCounts();
  apShowFocus();
}
let apFocusShown = null;
function apShowFocus() {           // the note and the scroll, once per click from the Filled column (D76)
  const id = apFocus && apFocus.startsWith('done:') ? apFocus.slice(5) : null;
  const note = $('apFocusNote');
  if (note) note.hidden = !id || !apData.items.some(it => it.application_id === id && it.approval !== 'approved');
  if (!id || apFocusShown === id) return;
  apFocusShown = id;
  const el = document.querySelector(`#apList [data-ap="${CSS.escape(id)}"]`) || document.querySelector(`#apHand [data-hand="${CSS.escape(id)}"]`);
  if (el) { el.classList.add('focus'); setTimeout(() => el.scrollIntoView({block: 'start', behavior: 'smooth'}), 50); }
}
function apSelected() { return apData ? apData.items.filter(it => it.approval !== 'approved' && !apOff.has(it.application_id)).map(it => it.application_id) : []; }
function apCounts() {
  const s = S(), n = apSelected().length, total = apData.items.filter(it => it.approval !== 'approved').length;
  $('apSel').textContent = s.apSel(n);
  $('apGo').textContent = s.apGo(n);
  $('apGo').disabled = !n;
  $('apAll').checked = n === total;
  $('apAll').indeterminate = n > 0 && n < total;
}
$('apHand').addEventListener('click', async e => {
  const o = e.target.closest('[data-hand-open],[data-hand-again],[data-hand-cancel]');
  if (!o) return;
  try {
    if (o.dataset.handCancel) await post('/api/handoff/cancel', {id: o.dataset.handCancel});
    else await post('/api/handoff', {id: o.dataset.handOpen || o.dataset.handAgain, again: !!o.dataset.handAgain});
  } catch (err) { flash(S().failed(err.message)); }
  loadApprove();
});
$('apList').addEventListener('input', e => {
  if (apEditing && e.target.matches('textarea[data-ae-val],input[type=text][data-ae-val]')) apEditing.val = e.target.value;
});
$('apList').addEventListener('change', e => {
  if (!apEditing) return;
  const t = e.target;
  if (t.matches('input[type=radio][data-ae-val]')) {
    apEditing.val = t.value;
    t.closest('.pick').querySelectorAll('label').forEach(l => l.classList.toggle('on', l.contains(t)));
  } else if (t.matches('[data-ae-multi]')) {
    apEditing.val = t.checked ? [...new Set([...apEditing.val, t.value])] : apEditing.val.filter(x => x !== t.value);
    t.closest('label').classList.toggle('on', t.checked);
  } else if (t.matches('[data-ae-kb]')) apEditing.kb = t.checked;
});
$('apList').addEventListener('change', e => {
  const box = e.target.closest('[data-ap-pick]');
  if (!box) return;
  const row = box.closest('[data-ap]'), id = row.dataset.ap;
  box.checked ? apOff.delete(id) : apOff.add(id);
  row.classList.toggle('off', !box.checked);
  apCounts();
});
$('apList').addEventListener('click', async e => {
  const job = e.target.closest('[data-auto-job]');
  if (job) {                                   // open this application here; say so if it fails instead of doing nothing
    e.preventDefault(); e.stopPropagation();
    try { await openJob(job.dataset.autoJob, 'auto'); } catch (err) { flash(S().failed(err.message)); }
    return;
  }
  const ao = e.target.closest('[data-ae-open]');
  if (ao) {
    const a = apEditAnswer(Number(ao.dataset.aeOpen));
    if (a) apEditing = {id: a.id, kb: false, val: Array.isArray(a.answer) ? [...a.answer] : a.kind === 'multi_choice' ? [] : (a.answer ?? '')};
    renderApprove();
    return;
  }
  if (apEditing && e.target.closest('[data-ae-polish],[data-pl-again]')) {
    const s = S(), a = apEditAnswer(apEditing.id), it = apEditItem(apEditing.id), ed = apEditing;
    if (!String(ed.val).trim()) { flash(s.plEmpty); return; }
    ed.polish = {busy: true}; renderApprove();
    try { ed.polish = await askPolish(a.question, ed.val, it && it.company, it && it.title); }
    catch (err) { ed.polish = null; flash(s.failed(err.message)); }
    if (apEditing === ed) renderApprove();
    return;
  }
  if (apEditing && e.target.closest('[data-pl-use]')) { apEditing.val = apEditing.polish.text; apEditing.polish = null; renderApprove(); return; }
  if (apEditing && e.target.closest('[data-pl-keep]')) { apEditing.polish = null; renderApprove(); return; }
  if (e.target.closest('[data-ae-cancel]')) { apEditing = null; renderApprove(); return; }
  if (e.target.closest('[data-ae-save]')) {
    const s = S(), v = apEditing.val;
    if (Array.isArray(v) ? !v.length : !String(v).trim()) { flash(s.apPickOne); return; }
    try {
      const r = await post('/api/answer', {id: apEditing.id, answer: v, save_kb: apEditing.kb});
      apEditing = null;
      flash(r.voided ? s.apSavedVoid : s.apSaved);
      await loadApprove();
    } catch (err) { flash(s.failed(err.message)); }
    return;
  }
  const full = e.target.closest('[data-ap-full]');
  if (full) { apFull.add(full.dataset.apFull); renderApprove(); return; }
  const b = e.target.closest('[data-ap-open]');
  if (!b) return;
  const id = b.closest('[data-ap]').dataset.ap;
  apOpen.has(id) ? apOpen.delete(id) : apOpen.add(id);
  renderApprove();
});
$('apAll').addEventListener('change', e => {
  apData.items.forEach(it => e.target.checked ? apOff.delete(it.application_id) : apOff.add(it.application_id));
  renderApprove();
});
$('apGo').addEventListener('click', async () => {
  const ids = apSelected(), s = S();
  if (!ids.length || !confirm(s.apConfirm(ids.length))) return;
  try {
    const r = await post('/api/approve', {ids});
    flash(s.apDone(r.approved.length, r.skipped.length));
    await loadApprove();
    refresh(false);
  } catch (err) { flash(s.failed(err.message)); }
});
applyStatic();
renderStatus();
refresh(true);
refreshTimer = setInterval(() => refresh(false), 120000);

// D82: one dashboard window at a time. Each start of the desktop app opens a new window; the newest one to load
// wins and an older one closes itself the next time it checks in (a window the app opened can close itself).
const winId = Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
async function windowCheck(loaded) {
  try {
    const r = await post('/api/window', {id: winId, loaded});
    if (r.close) window.close();
  } catch (e) { /* the agent is restarting: check again later */ }
}
windowCheck(true);
setInterval(() => windowCheck(false), 15000);
