/* 親子活動追蹤：讀取 data/venues.json 與 data/events.json（親子館、自費場館、公共圖書館的活動），
   依地點、日期、狀態、年齡篩選並排程顯示；「展覽」「藝術館」分頁另外讀取 data/exhibitions.json。 */
{

  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ESC[c]);
  const safeUrl = u => (/^https?:\/\//i.test(String(u || '')) ? String(u) : '');
  /* Google 地圖連結：只放在活動列的場館名稱與場館卡片的地址，以「場館名稱＋地址」搜尋 */
  const MAPS = 'https://www.google.com/maps/search/?api=1&query=';
  const plain = s => String(s || '').replace(/（[^）]*）|\([^)]*\)/g, ' ').replace(/\s+/g, ' ').trim();
  const venueMap = v => MAPS + encodeURIComponent(plain(`${v.name} ${v.address || ''}`));
  const eventVenueMap = x => (x.ven ? venueMap(x.ven)
    : (x.venueName || x.address ? MAPS + encodeURIComponent(plain(`${x.venueName || ''} ${x.address || ''}`)) : ''));
  const linkCell = (text, href) => (href
    ? `<a href="${esc(href)}" target="_blank" rel="noopener" title="在 Google 地圖開啟">${esc(text)}</a>`
    : esc(text));
  const num = n => Number(n).toLocaleString('zh-TW');
  const WD = ['日', '一', '二', '三', '四', '五', '六'];
  const PAGE = 120;
  const STORE = 'daycare-filters-v1';
  const GROUP = { open: 'avail', onsite: 'avail', phone: 'avail', info: 'avail', upcoming: 'upcoming', full: 'full', closed: 'ended', cancelled: 'ended' };
  /* 「類型」篩選的全部選項；新增類型時，舊的篩選設定會自動勾選預設開啟的新類型（見 loadState） */
  const KINDS = ['activity', 'course', 'show', 'library', 'adult', 'space'];
  const OLD_KINDS = ['activity', 'course', 'show', 'adult', 'space'];
  const DEFAULTS = { view: 'events', loc: 'all', range: '30', groups: ['avail', 'upcoming', 'full'], kinds: ['activity', 'course', 'show', 'library', 'adult'], kindsKnown: KINDS, birth: '', dist: '', q: '', free: false, day: '', venue: '', xcity: '', xall: false, xq: '' };
  const VIEWS = [{ id: 'events', name: '親子活動' }, { id: 'expo', name: '展覽' }, { id: 'art', name: '藝術館' }];
  const VTYPE = { public: 0, library: 1, paid: 2 };
  const XTAB = {
    expo: { name: '展覽', lead: '臺北市、新北市、桃園市、臺中市、臺南市的博物館、文創園區、紀念館與科學館中，與親子相關的展覽。' },
    art: { name: '藝術館', lead: '臺北市、新北市、桃園市、臺中市、臺南市的美術館與藝文空間中，與親子相關的藝術展（包含館方的兒童展區與兒童美術館）。' },
  };
  const CITIES = ['', '臺北市', '新北市', '桃園市', '臺中市', '臺南市'];
  const TITLE = document.title;
  const reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* ---------- dates (always Taiwan time; date-only strings are handled as plain parts) ---------- */
  const TW_FMT = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Taipei', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
  function twNow() {
    const p = {};
    for (const x of TW_FMT.formatToParts(new Date())) p[x.type] = x.value;
    return { date: `${p.year}-${p.month}-${p.day}`, time: `${p.hour === '24' ? '00' : p.hour}:${p.minute}` };
  }
  const ymd = s => String(s).split('-').map(Number);
  const dayObj = s => { const [y, m, d] = ymd(s); return new Date(y, m - 1, d, 12); };
  const fmt = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  const addDays = (s, n) => { const d = dayObj(s); d.setDate(d.getDate() + n); return fmt(d); };
  const diffDays = (a, b) => Math.round((dayObj(b) - dayObj(a)) / 864e5);
  const md = s => { const [, m, d] = ymd(s); return `${m}/${d}`; };
  const wd = s => WD[dayObj(s).getDay()];
  const fmtDT = s => (s ? `${md(s.slice(0, 10))} ${s.slice(11, 16)}`.trim() : '');
  function relText(s) {
    const n = diffDays(NOW.date, s);
    return n === 0 ? '今天' : n === 1 ? '明天' : n === 2 ? '後天' : `${n} 天後`;
  }
  function ageMonths(birth, on) {
    const [by, bm, bd] = ymd(birth);
    const [y, m, d] = ymd(on);
    return (y - by) * 12 + (m - bm) - (d < bd ? 1 : 0);
  }
  function ageLabel(months) {
    if (months < 0) return '尚未出生';
    const y = Math.floor(months / 12), m = months % 12;
    return y ? (m ? `${y} 歲 ${m} 個月` : `${y} 歲`) : `${m} 個月`;
  }

  /* ---------- state ---------- */
  function loadState() {
    let saved = {};
    try { saved = JSON.parse(localStorage.getItem(STORE) || '{}') || {}; } catch (e) { saved = {}; }
    const st = { ...DEFAULTS, ...saved, day: '', venue: '' };
    for (const k of ['groups', 'kinds']) if (!Array.isArray(st[k])) st[k] = DEFAULTS[k].slice();
    // 之前儲存的設定沒看過的類型（例如新加入的圖書館活動）依預設勾選；使用者取消勾選過的類型維持不變
    const known = Array.isArray(saved.kindsKnown) ? saved.kindsKnown : Array.isArray(saved.kinds) ? OLD_KINDS : KINDS;
    st.kinds = st.kinds.filter(k => KINDS.includes(k));
    for (const k of DEFAULTS.kinds) if (!known.includes(k) && !st.kinds.includes(k)) st.kinds.push(k);
    st.kindsKnown = KINDS.slice();
    if (!/^\d{4}-\d{2}-\d{2}$/.test(st.birth || '')) st.birth = '';
    if (!VIEWS.some(v => v.id === st.view)) st.view = 'events';
    if (!CITIES.includes(st.xcity)) st.xcity = '';
    if (typeof st.xq !== 'string') st.xq = '';
    st.xall = !!st.xall;
    return st;
  }
  function saveState() {
    const { day, venue, ...keep } = S;
    try { localStorage.setItem(STORE, JSON.stringify(keep)); } catch (e) { /* storage unavailable */ }
  }

  let S = loadState();
  let D = null;
  let NOW = twNow();
  let END = '';
  let Q = [];
  let XQ = [];
  let shown = PAGE;
  let current = [];
  let showAllReminders = false;

  /* ---------- loading ---------- */
  async function getJSON(url, onBytes) {
    const res = await fetch(url, { cache: 'no-cache' });
    if (!res.ok) throw new Error(`${url} 回應 HTTP ${res.status}`);
    if (!res.body || !res.body.getReader) return res.json();
    const reader = res.body.getReader();
    const chunks = [];
    let n = 0;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      chunks.push(value);
      n += value.length;
      onBytes(n);
    }
    const all = new Uint8Array(n);
    let o = 0;
    for (const c of chunks) { all.set(c, o); o += c.length; }
    return JSON.parse(new TextDecoder('utf-8').decode(all));
  }

  function prepare(v, e) {
    const locs = v.locations || [];
    const venues = (v.venues || []).map(x => ({ ...x, near: x.near || [], closures: x.closures || [], calendars: x.calendars || [], links: x.links || [], regSchedule: x.regSchedule || [] }));
    const venueById = Object.fromEntries(venues.map(x => [x.id, x]));
    const events = (e.events || []).map(x => {
      const ven = venueById[x.venueId] || null;
      const k = x.adultOnly ? 'adult' : (x.kind || 'activity');
      const hay = [x.title, ven ? ven.name : x.venueName, x.category, x.place, x.speaker, x.desc, x.condition].filter(Boolean).join(' ').toLowerCase();
      return { ...x, ven, near: ven ? ven.near : (x.near || []), k, g: GROUP[x.status] || 'avail', hay, approx: ven ? !!ven.approx : false };
    });
    return { locs, locById: Object.fromEntries(locs.map(l => [l.id, l])), venues, venueById, events, sources: e.sources || {}, generatedAt: e.generatedAt || v.generatedAt || '' };
  }
  /* 展覽資料載入失敗時只影響兩個展覽分頁 */
  function prepareExpo(doc) {
    if (!doc || doc.error) return { list: [], sources: {}, generatedAt: '', error: (doc && doc.error) || '沒有資料' };
    const list = (doc.exhibitions || []).filter(x => x && x.title && (x.tab === 'expo' || x.tab === 'art')).map(x => ({
      ...x, hay: [x.title, x.venue, x.place, x.city, x.kidWhy, x.desc].filter(Boolean).join(' ').toLowerCase(),
    }));
    return { list, sources: doc.sources || {}, generatedAt: doc.generatedAt || '', error: '' };
  }

  /* ---------- filtering ---------- */
  const locName = id => (D.locById[id] ? D.locById[id].name : '');
  /* 以行政區界定的地點（臺中市區）：距離自中心點起算 */
  const isArea = id => !!(D.locById[id] && D.locById[id].districts);
  const locLabel = id => (isArea(id) ? `${locName(id)}中心` : locName(id));
  function nearHit(near) {
    if (S.loc === 'all') return !S.dist || near.some(n => n.km <= Number(S.dist));
    const n = near.find(x => x.loc === S.loc);
    return !!n && (!S.dist || n.km <= Number(S.dist));
  }
  function matches(x, { loc = true, day = true } = {}) {
    if (x.date < NOW.date) return false;
    if (day) {
      if (S.day) { if (x.date !== S.day) return false; } else if (x.date > END) return false;
    }
    if (loc && !nearHit(x.near)) return false;
    if (S.venue && x.venueId !== S.venue) return false;
    if (!S.groups.includes(x.g)) return false;
    if (!S.kinds.includes(x.k)) return false;
    if (S.free && x.fee !== 0) return false;
    if (!ageOk(x)) return false;
    if (Q.length && !Q.every(t => x.hay.includes(t))) return false;
    return true;
  }
  function ageOk(x) {
    if (!S.birth || x.k === 'adult' || (x.ageMin == null && x.ageMax == null)) return true;
    const a = ageMonths(S.birth, x.date);
    return a >= (x.ageMin ?? 0) && a <= (x.ageMax ?? 999);
  }
  function venuesInScope(ignoreVenue) {
    return D.venues.filter(v => nearHit(v.near) && (ignoreVenue || !S.venue || v.id === S.venue));
  }

  /* ---------- rendering ---------- */
  function render() {
    END = S.range === 'all' ? '9999-12-31' : addDays(NOW.date, Number(S.range) - 1);
    Q = S.q.trim().toLowerCase().split(/\s+/).filter(Boolean);
    XQ = S.xq.trim().toLowerCase().split(/\s+/).filter(Boolean);
    current = D.events.filter(x => matches(x));
    const events = S.view === 'events';
    for (const el of $$('.ev-only')) el.hidden = !events;
    $('#xview').hidden = events;
    document.title = events ? TITLE : `${XTAB[S.view].name}｜${TITLE}`;
    renderMeta();
    renderViews();
    if (events) {
      renderFilterSummary();
      renderLocs();
      renderStrip();
      renderActive();
      renderList();
      renderReminders();
      renderClosures();
      renderVenues();
    } else {
      renderExpo();
    }
    saveState();
  }

  function renderViews() {
    const unit = S.xall ? '檔展覽' : '檔親子展覽';
    const sub = {
      events: `${num(current.length)} 場活動`,
      expo: D.expo.error ? '暫時無法載入' : `${num(expoCount('expo'))} ${unit}`,
      art: D.expo.error ? '暫時無法載入' : `${num(expoCount('art'))} ${unit}`,
    };
    $('#views').innerHTML = VIEWS.map(v => {
      const on = S.view === v.id;
      const href = v.id === 'events' ? `#${S.loc}` : `#${v.id}`;
      return `<a class="view${on ? ' on' : ''}" href="${esc(href)}"${on ? ' aria-current="page"' : ''}><b>${esc(v.name)}</b><small>${esc(sub[v.id])}</small></a>`;
    }).join('');
  }

  function renderMeta() {
    const g = D.generatedAt ? new Date(D.generatedAt) : null;
    const stamp = g && !isNaN(g) ? fmtStamp(D.generatedAt) : '未知';
    const expoN = D.expo.error ? '' : `、${num(D.expo.list.filter(x => !x.end || x.end >= NOW.date).length)} 檔展覽`;
    $('#meta').innerHTML = `<span>資料更新：<b>${esc(stamp)}</b></span><span>${num(D.events.length)} 筆活動、${num(D.venues.length)} 個場館${expoN}</span>`;
    const alerts = [];
    if (g && !isNaN(g)) {
      const hours = (Date.now() - g.getTime()) / 36e5;
      if (hours > 36) alerts.push(`資料已 ${Math.floor(hours / 24)} 天未更新，可能是自動更新暫停。名額與狀態請以官方網站為準。`);
    }
    // 只提醒目前分頁用到的來源
    const bad = Object.values(S.view === 'events' ? D.sources : D.expo.sources).filter(s => !s.ok && s.error !== 'skipped');
    if (bad.length) alerts.push(`以下來源本次更新失敗，暫時顯示上次成功取得的資料：${bad.map(s => s.label).join('、')}。`);
    $('#alerts').innerHTML = alerts.map(a => `<p class="alert" role="status">${esc(a)}</p>`).join('');
  }
  function fmtStamp(iso) {
    if (!iso) return '—';
    const d = new Date(iso);
    if (isNaN(d)) return '—';
    const p = {};
    for (const x of TW_FMT.formatToParts(d)) p[x.type] = x.value;
    const date = `${p.year}-${p.month}-${p.day}`;
    return `${md(date)}（${wd(date)}）${p.hour === '24' ? '00' : p.hour}:${p.minute}`;
  }

  function renderFilterSummary() {
    const range = { 7: '7 天內', 14: '14 天內', 30: '30 天內', all: '全部日期' }[S.range] || '';
    const parts = [S.day ? `只看 ${md(S.day)}` : range, `狀態 ${S.groups.length} 項`, `類型 ${S.kinds.length} 項`];
    if (S.birth) parts.push('依孩子年齡');
    if (S.dist) parts.push(`${S.dist} 公里內`);
    if (S.free) parts.push('只看免費');
    if (S.q.trim()) parts.push(`關鍵字「${S.q.trim()}」`);
    $('#fsum').textContent = parts.join('，');
  }

  function renderLocs() {
    const counts = { all: 0 };
    for (const l of D.locs) counts[l.id] = 0;
    for (const x of D.events) {
      if (!matches(x, { loc: false })) continue;
      if (!S.dist || x.near.some(n => n.km <= Number(S.dist))) counts.all++;
      for (const n of x.near) if (n.loc in counts && (!S.dist || n.km <= Number(S.dist))) counts[n.loc]++;
    }
    const items = [{ id: 'all', name: '全部地點' }, ...D.locs];
    $('#locs').innerHTML = items.map(l => {
      const on = S.loc === l.id;
      return `<a class="loc${on ? ' on' : ''}" href="#${esc(l.id)}"${on ? ' aria-current="page"' : ''} title="${esc(l.fullName || l.name)}"><span>${esc(l.name)}</span><b>${num(counts[l.id] || 0)}</b></a>`;
    }).join('');
  }

  function closuresByDay(scope, from, to) {
    const out = {};
    for (const v of scope) for (const c of v.closures) {
      if (c.date < from || c.date > to) continue;
      (out[c.date] = out[c.date] || []).push({ v, text: c.text });
    }
    return out;
  }

  function renderStrip() {
    const days = Array.from({ length: 14 }, (_, i) => addDays(NOW.date, i));
    const by = Object.fromEntries(days.map(d => [d, { avail: 0, upcoming: 0, full: 0, ended: 0 }]));
    for (const x of D.events) if (by[x.date] && matches(x, { day: false })) by[x.date][x.g]++;
    const closed = closuresByDay(venuesInScope(false), days[0], days[13]);
    const MAX = 24;
    $('#strip').innerHTML = days.map((d, i) => {
      const c = by[d];
      const total = c.avail + c.upcoming + c.full + c.ended;
      const kinds = [['d-a', c.avail], ['d-u', c.upcoming], ['d-f', c.full], ['d-e', c.ended]];
      let left = MAX, dots = '';
      for (const [cls, n] of kinds) { const k = Math.min(n, left); dots += `<i class="dot ${cls}"></i>`.repeat(k); left -= k; }
      const extra = total > MAX ? `<em>+${total - MAX}</em>` : '';
      const mon = dayObj(d).getDay() === 1;
      const note = closed[d] ? `${closed[d].length} 館休館` : (mon ? '週一多數休館' : '');
      const label = total ? `<b>${c.avail}</b><span class="dl"> 可報名</span>` : esc(note ? '休館' : '—');
      const on = S.day === d;
      return `<button type="button" class="day${on ? ' on' : ''}${mon ? ' mon' : ''}" data-day="${d}" aria-pressed="${on}" aria-label="${md(d)} 星期${wd(d)}：共 ${total} 場，${c.avail} 場可報名${note ? '，' + note : ''}">` +
        `<span class="dh"><b>${md(d)}</b><small>${i === 0 ? '今天' : '週' + wd(d)}</small></span>` +
        `<span class="dots">${dots}${extra}</span><span class="dn">${label}</span></button>`;
    }).join('');
  }

  function renderActive() {
    const chips = [];
    if (S.day) chips.push(`<button type="button" data-clear="day">只看 ${md(S.day)}（${wd(S.day)}）✕</button>`);
    if (S.venue && D.venueById[S.venue]) chips.push(`<button type="button" data-clear="venue">只看 ${esc(D.venueById[S.venue].name)} ✕</button>`);
    if (S.birth) {
      const a = ageMonths(S.birth, NOW.date);
      chips.push(`<button type="button" data-clear="birth">孩子目前 ${esc(ageLabel(a))} ✕</button>`);
    }
    $('#active').innerHTML = chips.join('');
    const c = { avail: 0, upcoming: 0, full: 0, ended: 0 };
    for (const x of current) c[x.g]++;
    const parts = [`共 ${num(current.length)} 場`];
    if (c.avail) parts.push(`可報名 ${num(c.avail)}`);
    if (c.upcoming) parts.push(`尚未開放 ${num(c.upcoming)}`);
    if (c.full) parts.push(`額滿 ${num(c.full)}`);
    if (c.ended) parts.push(`已截止 ${num(c.ended)}`);
    $('#summary').textContent = parts.join('，');
  }

  function statusText(x) {
    switch (x.status) {
      case 'open': return x.source === 'culture' ? (x.statusText || '售票中') : '報名中';
      case 'upcoming': return x.regStart ? `${fmtDT(x.regStart)} 開放` : '尚未開放';
      case 'full': return /候補/.test(x.statusText || '') ? '額滿可候補' : '額滿';
      case 'closed': return x.statusText === '報名截止' ? '報名截止' : '報名結束';
      case 'cancelled': return '已取消';
      case 'onsite': return '現場報名';
      case 'phone': return x.statusText || '電話預約';
      default: return x.statusText || '詳見官網';
    }
  }
  function goLabel(x) {
    if (x.source === 'culture') return '售票／介紹';
    if (x.status === 'open') return '報名';
    return '官網';
  }

  function detail(x) {
    const rows = [];
    // 場館名稱已顯示在活動列（並連到 Google 地圖）；這裡只補充館內空間或館外地點，名稱重複就不再列出
    const where = x.ven ? x.ven.name : (x.venueName || '');
    if (x.place && !where.includes(x.place)) rows.push(['地點', x.place]);
    if (x.address) rows.push(['地址', x.address]);
    if (x.regStart || x.regEnd) rows.push(['報名期間', `${fmtDT(x.regStart) || '—'} ～ ${fmtDT(x.regEnd) || '—'}`]);
    if (x.speaker) rows.push(['講師', x.speaker]);
    if (x.condition) rows.push(['說明', x.condition]);
    if (x.status === 'phone' && x.ven && x.ven.phone) rows.push(['電話', x.ven.phone]);
    if (x.stale) rows.push(['提醒', '此來源本次更新失敗，以下為上次成功取得的資料']);
    if (!rows.length && !x.desc) return '';
    return `<details><summary>詳情</summary><dl>${rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join('')}</dl>${x.desc ? `<p class="desc">${esc(x.desc)}</p>` : ''}</details>`;
  }

  function row(x) {
    const where = x.ven ? x.ven.name : (x.venueName || '');
    const n = S.loc !== 'all' ? x.near.find(v => v.loc === S.loc) : x.near[0];
    const dist = n ? `${S.loc === 'all' || isArea(n.loc) ? `距${locLabel(n.loc)} ` : ''}${x.approx ? '約 ' : ''}${n.km.toFixed(1)} km` : '';
    const left = x.remaining != null ? Math.max(0, x.remaining) : null;
    const seats = left != null && x.capacity ? `剩 ${left}／${x.capacity} 名` : left != null ? `剩 ${left} 名` : x.capacity ? `名額 ${x.capacity}` : '';
    const tags = [...new Set([x.ageText, x.feeText, seats, x.category && x.category !== x.title ? x.category : '', x.k === 'adult' ? '親職講座' : ''].filter(Boolean))];
    const url = safeUrl(x.url || (x.ven && x.ven.booking) || '');
    const endAt = x.end || x.start;
    const past = x.date === NOW.date && endAt && endAt < NOW.time;
    const pillAlt = x.g === 'avail' && x.status !== 'open' ? ' alt' : '';
    return `<article class="ev g-${x.g}${past ? ' past' : ''}${x.status === 'cancelled' ? ' cx' : ''}">` +
      `<p class="tm"><b>${esc(x.start || '全天')}</b>${x.end ? `<span>至 ${esc(x.end)}</span>` : ''}</p>` +
      `<div class="bd"><h4>${esc(x.title)}</h4>` +
      `<p class="wh"><span>${linkCell(where, where ? eventVenueMap(x) : '')}</span>${dist ? `<span class="km">${esc(dist)}</span>` : ''}</p>` +
      `<p class="tg">${tags.map(t => `<span>${esc(t)}</span>`).join('')}${x.stale ? '<span class="stale">上次資料</span>' : ''}</p>` +
      `${detail(x)}</div>` +
      `<div class="st"><span class="pill p-${x.g}${pillAlt}">${esc(statusText(x))}</span>` +
      `${url ? `<a class="btn go" href="${esc(url)}" target="_blank" rel="noopener">${goLabel(x)}</a>` : ''}</div></article>`;
  }

  function renderList() {
    const box = $('#list');
    const more = $('#more');
    if (!current.length) {
      box.innerHTML = '<p class="empty">目前沒有符合條件的活動。可以放寬「狀態」「類型」「期間」，清除生日或關鍵字，或改選其他地點。</p>';
      more.hidden = true;
      return;
    }
    const perDay = {};
    for (const x of current) perDay[x.date] = (perDay[x.date] || 0) + 1;
    let html = '', cur = '';
    for (const x of current.slice(0, shown)) {
      if (x.date !== cur) {
        if (cur) html += '</div>';
        cur = x.date;
        const rel = diffDays(NOW.date, cur);
        html += `<div class="dg"><h3 class="dayh">${md(cur)}<span>星期${wd(cur)}</span>${rel <= 2 ? `<em>${relText(cur)}</em>` : ''}<small>${num(perDay[cur])} 場</small></h3>`;
      }
      html += row(x);
    }
    box.innerHTML = html + '</div>';
    const rest = current.length - Math.min(shown, current.length);
    more.hidden = rest <= 0;
    more.textContent = `再顯示 ${Math.min(rest, PAGE)} 場（還有 ${num(rest)} 場）`;
  }

  function reminders() {
    const scope = venuesInScope(false);
    const ids = new Set(scope.map(v => v.id));
    const end = addDays(NOW.date, 35);
    const map = new Map();
    const specific = new Set();
    const add = (date, time, label, v, ev) => {
      const key = `${date}T${time || '99:99'}|${label}|${v.city || ''}`;
      let r = map.get(key);
      if (!r) map.set(key, (r = { date, time, label, city: v.city || '', venues: [], events: [] }));
      if (!r.venues.includes(v.name)) r.venues.push(v.name);
      if (ev) r.events.push(ev);
    };
    const future = (date, time) => date >= NOW.date && date <= end && !(date === NOW.date && time && time <= NOW.time);
    for (const x of D.events) {
      if (x.status !== 'upcoming' || !x.regStart || !x.ven || !ids.has(x.ven.id) || !S.kinds.includes(x.k) || !ageOk(x)) continue;
      const date = x.regStart.slice(0, 10), time = x.regStart.slice(11, 16);
      if (!future(date, time)) continue;
      add(date, time, '活動報名開放', x.ven, x);
      specific.add(`${date}|${x.ven.id}`);
    }
    const [y, m] = ymd(NOW.date);
    for (const v of scope) for (const r of v.regSchedule) for (const d of r.days || []) for (let k = 0; k < 2; k++) {
      const dt = new Date(y, m - 1 + k, d, 12);
      if (dt.getDate() !== d) continue;
      const date = fmt(dt);
      if (!future(date, r.time)) continue;
      if (/報名/.test(r.label) && specific.has(`${date}|${v.id}`)) continue;
      add(date, r.time, /報名/.test(r.label) ? '活動報名開放' : r.label, v, null);
    }
    return [...map.values()].sort((a, b) => (a.date + (a.time || '99:99')).localeCompare(b.date + (b.time || '99:99')));
  }
  function nameList(names) {
    return names.length > 4 ? `${names.slice(0, 3).join('、')} 等 ${names.length} 館` : names.join('、');
  }

  function renderReminders() {
    const list = reminders();
    const base = window.matchMedia && window.matchMedia('(max-width: 999px)').matches ? 3 : 6;
    const limit = showAllReminders ? list.length : base;
    $('#remind').innerHTML = list.length ? list.slice(0, limit).map(r => {
      const rel = diffDays(NOW.date, r.date);
      const evs = r.events;
      const sample = evs.length ? `已公告 ${num(evs.length)} 場，例如「${evs[0].title}」` : '';
      return `<li class="rm"><p class="rd"><b>${md(r.date)}</b><small>星期${wd(r.date)}</small></p><div>` +
        `<p class="rt">${r.time ? `<time>${esc(r.time)}</time>` : ''}<span>${esc(r.label)}</span><span class="rel${rel <= 1 ? ' soon' : ''}">${relText(r.date)}</span></p>` +
        `<p class="rv">${esc(r.city ? r.city + '：' : '')}${esc(nameList(r.venues))}</p>${sample ? `<p class="re">${esc(sample)}</p>` : ''}</div></li>`;
    }).join('') : '<li class="empty">未來 5 週沒有已知的報名時間。</li>';
    const btn = $('#rm-more');
    btn.hidden = list.length <= base;
    btn.textContent = showAllReminders ? '收合' : `顯示其餘 ${list.length - base} 項`;
    const next = list.find(r => /報名|預約/.test(r.label));
    $('#next').textContent = next ? `下一波報名：${md(next.date)}（${wd(next.date)}）${next.time || ''} ${nameList(next.venues)}` : '';
  }

  function renderClosures() {
    const to = addDays(NOW.date, 30);
    const by = closuresByDay(venuesInScope(false), NOW.date, to);
    const days = Object.keys(by).sort();
    $('#closures').innerHTML = days.length ? days.map(d => {
      const groups = {};
      for (const { v, text } of by[d]) (groups[text] = groups[text] || []).push(v.name);
      const lines = Object.entries(groups).map(([t, names]) => `${esc(t)}：${esc(nameList(names))}`).join('<br>');
      return `<li><b>${md(d)}</b><span>星期${wd(d)}<br>${lines}</span></li>`;
    }).join('') : '<li><b>—</b><span>未來 30 天沒有公告的特別休館日。</span></li>';
  }

  function venueCard(v) {
    const near = S.loc === 'all' ? v.near.slice(0, 2) : v.near.filter(n => n.loc === S.loc);
    const dist = near.map(n => (n.km < 0.05 ? `${locLabel(n.loc)}（同地點）` : `${locLabel(n.loc)} ${v.approx ? '約 ' : ''}${n.km.toFixed(1)} km`)).join('、');
    const evs = D.events.filter(x => x.venueId === v.id && x.date >= NOW.date && x.date <= END && x.k !== 'space');
    const open = evs.filter(x => x.g === 'avail').length;
    const week = addDays(NOW.date, 6);
    const slots = D.events.filter(x => x.venueId === v.id && x.k === 'space' && x.status === 'open' && x.date >= NOW.date && x.date <= week).length;
    const closures = v.closures.filter(c => c.date >= NOW.date).slice(0, 3).map(c => `${md(c.date)} ${c.text}`).join('、');
    const rows = [['地址', v.address, v.address ? venueMap(v) : ''], ['電話', v.phone], ['開放', v.hours], ['費用', v.fee], ['報名', v.regRule], ['休館', closures], ['營運', v.operator], ['特色', v.notes]].filter(r => r[1]);
    const lib = v.type === 'library';
    const type = v.type === 'paid' ? '自費場館' : `${v.city || ''}${lib ? '公共圖書館' : '公共親子館'}`;
    const links = [];
    const book = safeUrl(v.booking);
    // 報名網址也列在連結裡時（例如圖書館的活動報名網），只放一顆按鈕並沿用連結的名稱
    const same = v.links.find(l => safeUrl(l.url) === book);
    const bookLabel = same ? same.label : v.type === 'paid' ? '官網／購票' : v.noEvents ? (v.bookingLabel || '最新活動（官網）') : '報名／預約';
    if (book) links.push(`<a class="btn pri" href="${esc(book)}" target="_blank" rel="noopener">${esc(bookLabel)}</a>`);
    for (const c of v.calendars) {
      const u = safeUrl(c.url);
      if (u) links.push(`<a class="btn" href="${esc(u)}" target="_blank" rel="noopener">${esc(Number(c.month.slice(5)))}月行事曆</a>`);
    }
    for (const l of v.links) {
      const u = safeUrl(l.url);
      if (u && u !== book) links.push(`<a class="btn" href="${esc(u)}" target="_blank" rel="noopener">${esc(l.label)}</a>`);
    }
    if (evs.length) links.push(`<button type="button" class="btn" data-venue="${esc(v.id)}">只看這館活動</button>`);
    const counts = v.noEvents && !evs.length
      ? `<span>本站沒有這館的活動資料，請點「${esc(bookLabel)}」查看</span>`
      : v.type === 'paid' && !evs.length
      ? '<span>現場或線上購票，無固定場次</span>'
      : `<span><b>${num(evs.length)}</b> 場活動</span><span><b>${num(open)}</b> 場${lib ? '可報名／參加' : '可報名'}</span>${slots ? `<span><b>${num(slots)}</b> 個入館時段可預約（7 天內）</span>` : ''}`;
    return `<article class="vc"><header><h3>${esc(v.name)}</h3><span class="tag${v.type === 'paid' ? ' paid' : lib ? ' lib' : ''}">${esc(type)}</span></header>` +
      `${dist ? `<p class="vd">距 ${esc(dist)}</p>` : ''}<p class="vn">${counts}</p>` +
      `<dl>${rows.map(([k, val, href]) => `<dt>${esc(k)}</dt><dd>${linkCell(val, href)}</dd>`).join('')}</dl>` +
      `${v.checked ? `<p class="hint">票價與時間為參考資訊，查核日期 ${esc(v.checked)}。</p>` : ''}` +
      `${v.hint ? `<p class="hint">${esc(v.hint)}</p>` : ''}` +
      `<p class="vb">${links.join('')}</p></article>`;
  }

  function renderVenues() {
    const list = venuesInScope(true).slice();
    const km = v => {
      const n = S.loc === 'all' ? v.near[0] : v.near.find(x => x.loc === S.loc);
      return n ? n.km : 99;
    };
    const order = v => VTYPE[v.type] ?? 0;
    list.sort((a, b) => order(a) - order(b) || km(a) - km(b));
    const n = t => list.filter(v => order(v) === VTYPE[t]).length;
    const libs = n('library');
    const where = S.loc === 'all' ? '全部地點周邊' : isArea(S.loc) ? `${locName(S.loc)}內` : `${locName(S.loc)}周邊`;
    const paid = n('paid');
    $('#ven-sub').textContent = `${where}：公共親子館 ${n('public')} 間${libs ? `、公共圖書館 ${libs} 間（近期有親子活動的分館）` : ''}${paid || S.loc === 'all' ? `、自費場館 ${paid} 間` : ''}`;
    $('#venues').innerHTML = list.map(venueCard).join('') || '<p class="empty">這個範圍內沒有場館。</p>';
  }

  /* ---------- 展覽、藝術館 ---------- */
  function expoMatches(x, tab) {
    if (x.tab !== tab) return false;
    if (x.end && x.end < NOW.date) return false; // 上次更新後才結束的展覽
    if (!S.xall && !x.kid) return false;
    if (S.xcity && x.city !== S.xcity) return false;
    if (XQ.length && !XQ.every(t => x.hay.includes(t))) return false;
    return true;
  }
  const expoCount = tab => D.expo.list.filter(x => expoMatches(x, tab)).length;

  /* 分組（展出中／即將開展）與標籤：只在有額外資訊時顯示標籤（快結束、開展日） */
  function expoStatus(x) {
    if (x.start && x.start > NOW.date) {
      const n = diffDays(NOW.date, x.start);
      return { soon: true, cls: 'p-upcoming', text: n === 1 ? '明天開展' : n <= 14 ? `${n} 天後開展` : `${md(x.start)} 開展` };
    }
    const left = x.end ? diffDays(NOW.date, x.end) : 99;
    if (left === 0) return { soon: false, cls: 'p-avail', text: '今天最後一天' };
    if (left < 14) return { soon: false, cls: 'p-avail', text: `剩 ${left + 1} 天` };
    return { soon: false, cls: '', text: '' };
  }
  function periodText(x) {
    if (!x.start && !x.end) return '常設展／長期展出';
    const year = NOW.date.slice(0, 4);
    const full = [x.start, x.end].some(d => d && d.slice(0, 4) !== year);
    // 30 天內的日期加上星期，方便安排週末
    const one = s => { const [y, m, d] = ymd(s); return `${full ? `${y}/` : ''}${m}/${d}${Math.abs(diffDays(NOW.date, s)) <= 30 ? `（${wd(s)}）` : ''}`; };
    return `${x.start ? one(x.start) : '即日起'} ～ ${x.end ? one(x.end) : '長期展出'}`;
  }

  function expoCard(x) {
    const st = expoStatus(x);
    const map = x.venue || x.address ? MAPS + encodeURIComponent(plain(`${x.venue || ''} ${x.address || ''}`)) : '';
    const tags = [];
    if (x.kid && x.kidWhy) tags.push(`<span class="kid">${esc(x.kidWhy)}</span>`);
    if (x.fee) tags.push(`<span>${esc(x.fee)}</span>`);
    if (x.city) tags.push(`<span>${esc(x.city)}</span>`);
    if (x.stale) tags.push('<span class="stale">上次資料</span>');
    const src = D.expo.sources[x.source];
    const rows = [['開放時間', x.hours], ['地址', x.address], ['資料來源', src && src.label],
      ['提醒', x.stale ? '此來源本次更新失敗，以下為上次成功取得的資料' : '']].filter(r => r[1]);
    const url = safeUrl(x.url);
    return `<article class="xc">` +
      `<p class="xs">${st.text ? `<span class="pill ${st.cls}">${esc(st.text)}</span>` : ''}<span class="xd">${esc(periodText(x))}</span></p>` +
      `<h4>${esc(x.title)}</h4>` +
      `<p class="wh"><span>${linkCell(x.venue || '', map)}</span>${x.place ? `<span class="km">${esc(x.place)}</span>` : ''}</p>` +
      `${tags.length ? `<p class="tg">${tags.join('')}</p>` : ''}` +
      `<details><summary>${x.desc ? '展覽介紹' : '詳情'}</summary><dl>${rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join('')}</dl>` +
      `${x.desc ? `<p class="desc">${esc(x.desc)}</p>` : ''}</details>` +
      `${url ? `<p class="vb"><a class="btn go" href="${esc(url)}" target="_blank" rel="noopener">展覽頁面</a></p>` : ''}</article>`;
  }

  function renderExpo() {
    const tab = S.view;
    $('#x-h').textContent = XTAB[tab].name;
    $('#x-lead').textContent = XTAB[tab].lead;
    if (D.expo.error) {
      $('#x-sum').textContent = '';
      $('#xlist').innerHTML = `<p class="empty">展覽資料暫時無法載入（${esc(D.expo.error)}）。請稍後重新整理。</p>`;
      return;
    }
    const list = D.expo.list.filter(x => expoMatches(x, tab));
    const now = [], soon = [];
    for (const x of list) (expoStatus(x).soon ? soon : now).push(x);
    // 也顯示一般展覽時，親子相關的排在前面；其餘依快結束、快開展排序
    const kidFirst = (a, b) => (S.xall ? (b.kid ? 1 : 0) - (a.kid ? 1 : 0) : 0);
    const byTitle = (a, b) => a.title.localeCompare(b.title, 'zh-Hant');
    now.sort((a, b) => kidFirst(a, b) || (a.end || '9999-12-31').localeCompare(b.end || '9999-12-31') || byTitle(a, b));
    soon.sort((a, b) => kidFirst(a, b) || a.start.localeCompare(b.start) || byTitle(a, b));
    const kids = list.filter(x => x.kid).length;
    $('#x-sum').textContent = list.length
      ? `共 ${num(list.length)} 檔${S.xall ? `（親子相關 ${num(kids)} 檔）` : ''}：展出中 ${num(now.length)}、即將開展 ${num(soon.length)}`
      : '';
    const group = (name, items) => (items.length
      ? `<section class="xg"><h3 class="dayh">${name}<small>${num(items.length)} 檔</small></h3><div class="xcards">${items.map(expoCard).join('')}</div></section>`
      : '');
    if (list.length) {
      $('#xlist').innerHTML = group('展出中', now) + group('即將開展', soon);
      return;
    }
    const hints = [!S.xall && '勾選「也顯示一般展覽」', S.xcity && '改選「全部」縣市', XQ.length && '清除關鍵字'].filter(Boolean);
    $('#xlist').innerHTML = `<p class="empty">目前沒有符合條件的${S.xall ? '' : '親子相關'}展覽。${hints.length ? `可以${hints.join('、')}。` : ''}</p>`;
  }

  function sourceItems(sources, unit) {
    return Object.values(sources).map(s => {
      const [cls, text] = s.ok ? ['ok', '更新正常'] : s.error === 'skipped' ? ['bad', '尚未更新'] : ['bad', '本次更新失敗，沿用上次資料'];
      return `<li><b>${esc(s.label)}</b><span class="${cls}">${text}</span>` +
        `<span>${num(s.count || 0)} ${unit}，最後成功更新 ${esc(fmtStamp(s.updatedAt))}</span></li>`;
    }).join('');
  }
  function renderSources() {
    $('#sources').innerHTML = sourceItems(D.sources, '筆');
    $('#x-sources').innerHTML = D.expo.error
      ? `<li><b>展覽資料</b><span class="bad">暫時無法載入</span><span>${esc(D.expo.error)}</span></li>`
      : sourceItems(D.expo.sources, '檔');
  }

  /* ---------- controls ---------- */
  function syncControls() {
    $('#f-range').value = S.range;
    $('#f-birth').value = S.birth;
    $('#f-dist').value = S.dist;
    $('#f-q').value = S.q;
    $('#f-free').checked = !!S.free;
    for (const el of $$('input[name=g]')) el.checked = S.groups.includes(el.value);
    for (const el of $$('input[name=k]')) el.checked = S.kinds.includes(el.value);
    $('#f-birth').max = NOW.date;
    for (const el of $$('input[name=xc]')) el.checked = el.value === S.xcity;
    $('#x-all').checked = !!S.xall;
    $('#x-q').value = S.xq;
  }
  function changed() { shown = PAGE; render(); }
  function scrollToResults() {
    const el = $('#results');
    if (el.getBoundingClientRect().top > window.innerHeight * 0.5) el.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth', block: 'start' });
  }
  function bindControls() {
    $('#filters').addEventListener('submit', e => e.preventDefault());
    $('#f-range').addEventListener('change', e => { S.range = e.target.value; S.day = ''; changed(); });
    $('#f-birth').addEventListener('change', e => { const v = e.target.value; S.birth = /^\d{4}-\d{2}-\d{2}$/.test(v) && v <= NOW.date ? v : ''; changed(); });
    $('#f-dist').addEventListener('change', e => { S.dist = e.target.value; changed(); });
    let t = 0;
    $('#f-q').addEventListener('input', e => { clearTimeout(t); t = setTimeout(() => { S.q = e.target.value; changed(); }, 200); });
    $('#f-free').addEventListener('change', e => { S.free = e.target.checked; changed(); });
    for (const el of $$('input[name=g]')) el.addEventListener('change', () => { S.groups = $$('input[name=g]:checked').map(i => i.value); changed(); });
    for (const el of $$('input[name=k]')) el.addEventListener('change', () => { S.kinds = $$('input[name=k]:checked').map(i => i.value); changed(); });
    $('#f-reset').addEventListener('click', () => {
      S = { ...DEFAULTS, groups: DEFAULTS.groups.slice(), kinds: DEFAULTS.kinds.slice(), kindsKnown: KINDS.slice(), loc: S.loc, birth: S.birth, view: S.view, xcity: S.xcity, xall: S.xall, xq: S.xq };
      syncControls();
      changed();
    });
    $('#strip').addEventListener('click', e => {
      const b = e.target.closest('[data-day]');
      if (!b) return;
      S.day = S.day === b.dataset.day ? '' : b.dataset.day;
      changed();
      if (S.day) scrollToResults();
    });
    $('#active').addEventListener('click', e => {
      const b = e.target.closest('[data-clear]');
      if (!b) return;
      const k = b.dataset.clear;
      if (k === 'birth') { S.birth = ''; syncControls(); } else S[k] = '';
      changed();
    });
    $('#venues').addEventListener('click', e => {
      const b = e.target.closest('[data-venue]');
      if (!b) return;
      S.venue = b.dataset.venue;
      S.day = '';
      changed();
      $('#results').scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth', block: 'start' });
    });
    $('#more').addEventListener('click', () => { shown += PAGE; renderList(); });
    $('#rm-more').addEventListener('click', () => { showAllReminders = !showAllReminders; renderReminders(); });
    // 展覽分頁
    $('#x-filters').addEventListener('submit', e => e.preventDefault());
    for (const el of $$('input[name=xc]')) el.addEventListener('change', () => { S.xcity = el.value; render(); });
    $('#x-all').addEventListener('change', e => { S.xall = e.target.checked; render(); });
    let xt = 0;
    $('#x-q').addEventListener('input', e => { clearTimeout(xt); xt = setTimeout(() => { S.xq = e.target.value; render(); }, 200); });
  }
  function readHash() {
    let h = location.hash.slice(1);
    try { h = decodeURIComponent(h); } catch (e) { /* 網址片段格式錯誤時當成沒有指定 */ }
    const isLoc = id => id === 'all' || D.locs.some(l => l.id === id);
    if (h === 'expo' || h === 'art') S.view = h;
    else if (isLoc(h)) { S.view = 'events'; S.loc = h; }
    if (!isLoc(S.loc)) S.loc = 'all';
    if (S.venue && !(D.venueById[S.venue] && nearHit(D.venueById[S.venue].near))) S.venue = '';
  }

  async function boot() {
    const meta = $('#meta');
    const got = { v: 0, e: 0, x: 0 };
    const progress = () => { meta.textContent = `載入資料中… ${num(Math.round((got.v + got.e + got.x) / 1024))} KB`; };
    try {
      const [v, e, x] = await Promise.all([
        getJSON('data/venues.json', n => { got.v = n; progress(); }),
        getJSON('data/events.json', n => { got.e = n; progress(); }),
        getJSON('data/exhibitions.json', n => { got.x = n; progress(); }).catch(err => ({ error: err.message })),
      ]);
      D = prepare(v, e);
      D.expo = prepareExpo(x);
    } catch (err) {
      meta.textContent = '資料載入失敗';
      $('#list').innerHTML = `<p class="empty">無法載入活動資料（${esc(err.message)}）。請以網站網址開啟本頁；若是直接開啟電腦上的檔案，請改用本機伺服器，例如在 docs 資料夾執行 python3 -m http.server。</p>`;
      return;
    }
    readHash();
    if (window.matchMedia && window.matchMedia('(max-width: 600px)').matches) $('#fbox').open = false;
    syncControls();
    bindControls();
    renderSources();
    render();
    window.addEventListener('hashchange', () => { readHash(); changed(); });
    setInterval(() => {
      const n = twNow();
      if (n.date !== NOW.date) { NOW = n; syncControls(); render(); } else if (n.time !== NOW.time) { NOW = n; renderReminders(); }
    }, 60000);
  }

  boot();
}
