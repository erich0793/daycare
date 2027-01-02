/* 親子活動追蹤：讀取 data/venues.json 與 data/events.json（親子館、自費場館、公共圖書館的活動），
   依地點、日期、狀態、年齡篩選並排程顯示。第一個畫面用不到的資料晚一點才讀：
   新北親子館的免費入館時段（data/spaces.json，網頁上稱「新北親子館免費自由玩時段」）在勾選時才讀取（孩子未滿 3 歲時預設勾選）；
   「展覽」「美術館」分頁的 data/exhibitions.json 在活動排程畫好後才讀取（直接開啟展覽分頁時一開始就讀取）。 */
{

  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  /* 內容沒變時不重寫：aria-live、role="status" 的區塊每次重寫都會讓螢幕閱讀器再唸一次 */
  const lastHTML = new WeakMap();
  function setHTML(el, html) {
    if (lastHTML.get(el) === html) return;
    lastHTML.set(el, html);
    el.innerHTML = html;
  }
  const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ESC[c]);
  const safeUrl = u => (/^https?:\/\//i.test(String(u || '')) ? String(u) : '');
  /* Google 地圖連結：只放在活動列的場館名稱與場館卡片的地址，以「場館名稱＋地址」搜尋 */
  const MAPS = 'https://www.google.com/maps/search/?api=1&query=';
  const plain = s => String(s || '').replace(/（[^）]*）|\([^)]*\)/g, ' ').replace(/\s+/g, ' ').trim();
  const venueMap = v => MAPS + encodeURIComponent(plain(`${v.name} ${v.address || ''}`));
  const eventVenueMap = x => (x.ven ? venueMap(x.ven)
    : (x.venueName || x.address ? MAPS + encodeURIComponent(plain(`${x.venueName || ''} ${x.address || ''}`)) : ''));
  /* 連到 Google 地圖的館名與地址：後面標一個「地圖」，看得出點了會打開地圖 */
  const linkCell = (text, href) => (href
    ? `<a class="maplink" href="${esc(href)}" target="_blank" rel="noopener" title="在 Google 地圖開啟"><span class="nm">${esc(text)}</span><span class="mapx" aria-hidden="true">地圖</span><span class="sr">（在 Google 地圖開啟）</span></a>`
    : esc(text));
  /* 電話號碼改成可以直接撥打的連結，例如「(02)2362-3022分機8220」「02-89652255、02-89652256」；其餘文字照原樣 */
  const TEL_RE = /(\(0\d{1,2}\)\s?\d{3,4}-?\d{3,4}|0\d{1,2}-\d{3,4}-?\d{3,4}|09\d{2}-?\d{3}-?\d{3})(\s*分機\s*(\d{1,5}))?/g;
  function telHTML(value) {
    const text = String(value);
    let out = '', last = 0;
    for (const m of text.matchAll(TEL_RE)) {
      const dial = m[1].replace(/\D/g, '') + (m[3] ? `,${m[3]}` : '');
      out += esc(text.slice(last, m.index)) + `<a href="tel:${dial}">${esc(m[0])}</a>`;
      last = m.index + m[0].length;
    }
    return out + esc(text.slice(last));
  }
  const num = n => Number(n).toLocaleString('zh-TW');
  const WD = ['日', '一', '二', '三', '四', '五', '六'];
  const PAGE = 40;  // 活動列表一次顯示的場數，其餘按「再顯示」
  const STORE = 'daycare-filters-v1';
  const FAV_STORE = 'daycare-favs-v1';  // 收藏的活動 { 活動代號: 日期 }：只存在這台裝置的瀏覽器（index.html 的 <head> 也會讀）
  const ALERTS_H = 'daycare-alerts-h';  // 上次來源提醒的高度（index.html 的 <head> 也會讀）
  let alertsHeight = -1;
  const STRIP_DOTS = 'daycare-strip';  // 上次日期列活動最多那天的圓點數（index.html 的空白日期格會讀）
  let stripMemo = '';
  function rememberStrip(k, d) {
    const val = JSON.stringify({ k, d });
    if (val === stripMemo) return;
    stripMemo = val;
    try { localStorage.setItem(STRIP_DOTS, val); } catch (e) { /* 無法使用 localStorage */ }
  }
  const GROUP = { open: 'avail', onsite: 'avail', phone: 'avail', info: 'avail', upcoming: 'upcoming', full: 'full', closed: 'ended', cancelled: 'ended' };
  /* 「類型」篩選的全部選項；新增類型時，舊的篩選設定會自動勾選預設開啟的新類型（見 loadState） */
  const KINDS = ['activity', 'course', 'show', 'library', 'adult', 'space'];
  const OLD_KINDS = ['activity', 'course', 'show', 'adult', 'space'];
  /* spaceSet：使用者自己勾選或取消過「新北親子館免費自由玩時段」；沒有的話依孩子年齡決定（見 autoSpace） */
  const DEFAULTS = { view: 'events', loc: 'all', range: '30', groups: ['avail', 'upcoming', 'full'], kinds: ['activity', 'course', 'show', 'library', 'adult'], kindsKnown: KINDS, spaceSet: false, birth: '', q: '', free: false, day: '', venue: '', xcity: '', xall: false, xq: '', xvenue: '', fav: false };
  /* 孩子未滿這個月齡時，預設顯示新北親子館的免費入館時段（自由玩） */
  const BABY_MONTHS = 36;
  /* 篩選條件的名稱（「已套用 N 項」與列表上方可清除的條件按鈕用） */
  const RANGE_NAMES = { 7: '7 天內', 14: '14 天內', 30: '30 天內', all: '全部日期' };
  const GROUP_NAMES = { avail: '可報名／參加', upcoming: '尚未開放', full: '額滿', ended: '已截止／取消' };
  const KIND_NAMES = { activity: '親子館活動', course: '信誼課程', show: '親子展演', library: '圖書館活動', adult: '親職講座', space: '新北親子館免費自由玩時段' };
  const VIEWS = [{ id: 'events', name: '親子館與圖書館' }, { id: 'paid', name: '自費場館' }, { id: 'expo', name: '展覽' }, { id: 'art', name: '美術館' }];
  /* 活動排程版面的兩個分頁：免費的公共親子館、圖書館、玩具銀行、育兒友善園等放「親子館與圖書館」；
     信誼等自費場館的活動，以及沒有場館資料的售票親子展演（標明免費的除外）放「自費場館」 */
  const isAct = v => v === 'events' || v === 'paid';
  /* 每個分頁都有「活動排程」（展覽分頁為「展覽排程」）與「場館資訊」；名稱要和 index.html 的切換列佔位一致 */
  const SUBS = [{ id: 'list', name: '活動排程', expo: '展覽排程' }, { id: 'venues', name: '場館資訊' }];
  /* 活動分頁的網址：#板橋、#paid/板橋，場館資訊再加 /venues（地點用 id）；只看某天或本週末時再加 ?day=2026-12-25（本週末為 ?day=we），
     網址可以加入書籤或傳給家人 */
  const actHash = (view = S.view, loc = S.loc, sub = S.sub, day = S.day) =>
    `${view === 'paid' ? 'paid/' : ''}${loc}${sub === 'venues' ? '/venues' : ''}${day ? `?day=${day}` : ''}`;
  const viewName = id => (VIEWS.find(v => v.id === id) || VIEWS[0]).name;
  const paidView = (view = S.view) => view === 'paid';
  /* 這些來源的活動在「自費場館」分頁，更新失敗時只在那個分頁提醒；其餘活動來源屬於「親子館與圖書館」 */
  const PAID_SOURCES = ['hsinyi', 'culture'];
  const VTYPE = { public: 0, library: 1, paid: 2 };
  // lead、more：標題下的說明，手機省略縣市名稱與 more（index.html 在資料載入前先放好相同的文字）
  const XTAB = {
    expo: { name: '展覽', venues: '展覽場館', lead: '博物館、文創園區、紀念館與科學館中親子相關的展覽', more: '' },
    art: { name: '美術館', venues: '美術館與藝廊', lead: '美術館、藝術中心與藝廊中親子相關的藝術展', more: '（包含館方的兒童展區與兒童美術館）' },
  };
  /* 展覽分頁的網址：#expo、#art，場館資訊再加 /venues */
  const expoHash = (view = S.view, sub = S.sub) => `${view}${sub === 'venues' ? '/venues' : ''}`;
  const subHash = (sub, view = S.view) => (isAct(view) ? actHash(view, S.loc, sub) : expoHash(view, sub));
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
    // 關鍵字不記住：下次打開時不會因為上次的關鍵字而只剩幾場（甚至 0 場）
    const st = { ...DEFAULTS, ...saved, day: '', venue: '', xvenue: '', q: '', xq: '', fav: false };
    delete st.dist;  // 舊版的「距離」篩選已移除
    for (const k of ['groups', 'kinds']) if (!Array.isArray(st[k])) st[k] = DEFAULTS[k].slice();
    // 之前儲存的設定沒看過的類型（例如新加入的圖書館活動）依預設勾選；使用者取消勾選過的類型維持不變
    const known = Array.isArray(saved.kindsKnown) ? saved.kindsKnown : Array.isArray(saved.kinds) ? OLD_KINDS : KINDS;
    st.kinds = st.kinds.filter(k => KINDS.includes(k));
    for (const k of DEFAULTS.kinds) if (!known.includes(k) && !st.kinds.includes(k)) st.kinds.push(k);
    st.kindsKnown = KINDS.slice();
    // 舊版的設定沒有 spaceSet：之前已經勾選入館時段的，當成使用者自己選的
    st.spaceSet = typeof saved.spaceSet === 'boolean' ? saved.spaceSet : st.kinds.includes('space');
    if (!/^\d{4}-\d{2}-\d{2}$/.test(st.birth || '')) st.birth = '';
    if (!VIEWS.some(v => v.id === st.view)) st.view = 'events';
    if (!CITIES.includes(st.xcity)) st.xcity = '';
    st.xall = !!st.xall;
    st.sub = 'list';  // 不記住「場館資訊」，沒有指定網址時一律從活動排程開始
    return st;
  }
  function saveState() {
    const { day, venue, sub, xvenue, q, xq, fav, ...keep } = S;
    try { localStorage.setItem(STORE, JSON.stringify(keep)); } catch (e) { /* storage unavailable */ }
  }

  let S = loadState();
  let D = null;
  let NOW = twNow();
  let FAV = loadFavs();
  let END = '';
  let Q = [];
  let XQ = [];
  let shown = PAGE;
  let current = [];
  let pastToday = [];  // 今天已經結束的場次（符合篩選條件），收在「今天稍早已結束」裡
  let showPast = false;  // 「今天稍早已結束」是否展開（不記住）
  let showAllReminders = false;
  let perDay = {};
  let venuesAll = '';  // 已展開全部場館的分頁與地點；換到其他分頁或地點時恢復收合
  let expoStarted = false;
  let openDay = '';   // 場館資訊的「哪天開放」：選的日期（YYYY-MM-DD；空白為未選，不記住）
  let openHalf = '';  // 時段：'' 整天、am 上午、pm 下午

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
      if (onBytes) onBytes(n);
    }
    const all = new Uint8Array(n);
    let o = 0;
    for (const c of chunks) { all.set(c, o); o += c.length; }
    return JSON.parse(new TextDecoder('utf-8').decode(all));
  }

  /* 同一個檔案只讀一次，之後再要就沿用同一個 Promise */
  const loads = {};
  const lazy = (url, onBytes) => loads[url] || (loads[url] = getJSON(url, onBytes));

  function prepEvent(x, venueById) {
    const ven = venueById[x.venueId] || null;
    const k = x.adultOnly ? 'adult' : (x.kind || 'activity');
    const hay = [x.title, ven ? ven.name : x.venueName, x.category, x.place, x.speaker, x.desc, x.condition].filter(Boolean).join(' ').toLowerCase();
    // 「自費場館」分頁的活動：依場館類型；沒有場館的活動（文化部親子展演）標明免費的才留在「親子館與圖書館」
    const paid = ven ? ven.type === 'paid' : PAID_SOURCES.includes(x.source) && x.fee !== 0;
    return { ...x, ven, near: ven ? ven.near : (x.near || []), k, g: GROUP[x.status] || 'avail', paid, hay };
  }
  function prepare(v, e) {
    const locs = v.locations || [];
    const venues = (v.venues || []).map(x => ({ ...x, near: x.near || [], closures: x.closures || [], calendars: x.calendars || [], links: x.links || [], regSchedule: x.regSchedule || [], openSlots: x.openSlots || {} }));
    const venueById = Object.fromEntries(venues.map(x => [x.id, x]));
    const events = (e.events || []).map(x => prepEvent(x, venueById));
    // 國定假日（政府行政機關辦公日曆表）：日期 -> 名稱，判斷某天是否開放（「哪天開放」）時使用
    const holidays = Object.fromEntries((v.holidays || []).filter(h => h && h.date).map(h => [h.date, h.name || '國定假日']));
    const tabOf = paid => (paid ? 'paid' : 'events');
    return {
      locs, locById: Object.fromEntries(locs.map(l => [l.id, l])), venues, venueById, events, holidays,
      activityCount: events.length,  // 不含入館時段
      spaces: 'none',  // 入館時段：none 尚未讀取、loading、ok、error
      expo: { loading: true, list: [], venues: [], venueById: {}, sources: {}, scope: {}, generatedAt: '', error: '' },
      sources: e.sources || {}, generatedAt: e.generatedAt || v.generatedAt || '',
      scope: sourceScope(venues.map(x => [x.source, tabOf(x.type === 'paid'), x.near]).concat(events.map(x => [x.source, tabOf(x.paid), x.near]))),
    };
  }
  /* 每個來源的場館與活動（展覽）出現在哪些分頁與地點（展覽分頁為縣市）：
     items 為 [來源, 分頁, 地點陣列]；來源更新失敗時，只在用到它的分頁與地點提醒（見 renderMeta） */
  function sourceScope(items) {
    const out = {};
    for (const [id, tab, places] of items) {
      if (!id) continue;
      const s = out[id] || (out[id] = { tabs: new Set(), places: new Set() });
      s.tabs.add(tab);
      for (const p of places || []) if (p) s.places.add(p);
    }
    return out;
  }
  /* 併入另外讀取的入館時段，排序與 scraper/build.py 相同：日期、開始時間、場館名稱、活動名稱 */
  const evKey = x => [x.date, x.start || '99:99', x.ven ? x.ven.name : (x.venueName || ''), x.title || ''];
  function mergeEvents(base, extra) {
    const seen = new Set(base.map(x => x.id));  // 舊版 events.json 本身含入館時段時不要重複
    const all = base.concat(extra.filter(x => !seen.has(x.id)));
    const keys = new Map(all.map(x => [x, evKey(x)]));
    return all.sort((a, b) => {
      const p = keys.get(a), q = keys.get(b);
      for (let i = 0; i < p.length; i++) if (p[i] !== q[i]) return p[i] < q[i] ? -1 : 1;
      return 0;
    });
  }
  function addSpaces(doc) {
    D.events = mergeEvents(D.events, ((doc && doc.events) || []).map(x => prepEvent(x, D.venueById)));
    D.spaces = 'ok';
  }
  /* 勾選「新北親子館免費自由玩時段」時才讀取；讀到後重新顯示 */
  function ensureSpaces() {
    if (D.spaces !== 'none') return;
    D.spaces = 'loading';
    lazy('data/spaces.json').then(addSpaces, () => { D.spaces = 'error'; }).then(() => render());
  }
  /* 展覽：活動排程畫好之後才讀取；讀到後更新分頁上的數量，正在看展覽分頁時重新顯示 */
  function ensureExpo() {
    if (expoStarted) return;
    expoStarted = true;
    lazy('data/exhibitions.json').then(prepareExpo, err => prepareExpo({ error: err.message })).then(x => {
      D.expo = x;
      renderSources();
      if (isAct(S.view)) { renderMeta(); renderViews(); } else render();
    });
  }
  /* 展覽資料載入失敗時只影響兩個展覽分頁。
     venues：本站直接讀取官網的展館與分館（場館資訊的卡片與地圖）；每檔展覽的 vkey 是所屬展館的卡片 id
     （桃園市立美術館的分館展覽 venueId 是本館，依展館名稱對到分館的卡片） */
  function prepareExpo(doc) {
    if (!doc || doc.error) return { list: [], venues: [], venueById: {}, sources: {}, scope: {}, generatedAt: '', error: (doc && doc.error) || '沒有資料' };
    const venues = (doc.venues || []).filter(v => v && v.id && v.name && (v.tab === 'expo' || v.tab === 'art'))
      .map(v => ({ ...v, closures: v.closures || [], kidAreas: v.kidAreas || [] }));
    const branch = Object.fromEntries(venues.filter(v => v.parent).map(v => [`${v.parent}|${v.name}`, v.id]));
    const list = (doc.exhibitions || []).filter(x => x && x.title && (x.tab === 'expo' || x.tab === 'art')).map(x => ({
      ...x, vkey: branch[`${x.venueId}|${x.venue}`] || x.venueId || '',
      hay: [x.title, x.venue, x.place, x.city, x.kidWhy, x.desc].filter(Boolean).join(' ').toLowerCase(),
    }));
    const scope = sourceScope(venues.map(v => [v.source, v.tab, [v.city]]).concat(list.map(x => [x.source, x.tab, [x.city]])));
    return { list, venues, venueById: Object.fromEntries(venues.map(v => [v.id, v])), sources: doc.sources || {}, scope, generatedAt: doc.generatedAt || '', error: '' };
  }

  /* ---------- filtering ---------- */
  const locName = id => (D.locById[id] ? D.locById[id].name : '');
  /* 以行政區界定的地點（臺中市區） */
  const isArea = id => !!(D.locById[id] && D.locById[id].districts);
  /* near：場館或活動屬於哪些地點分頁（資料檔不含距離與地點座標） */
  const nearHit = near => S.loc === 'all' || near.includes(S.loc);
  /* 地點包含哪些行政區：依這個地點收錄的場館地址（臺中市區依官方公布的行政區），例如「臺北市大安區、中正區」；
     只列行政區，不顯示距離與範圍 */
  const DIST_RE = /^\s*\d{0,6}\s*(臺北市|新北市|臺中市|桃園市|臺南市)?\s*([\u4e00-\u9fff]{1,3}?區)/;
  function locDistricts(locId, view = S.view) {
    const l = D.locById[locId];
    if (!l) return '';
    const by = new Map();  // 縣市 -> Map(行政區 -> 場館數)
    const add = (city, dist, n) => {
      if (!by.has(city)) by.set(city, new Map());
      by.get(city).set(dist, (by.get(city).get(dist) || 0) + n);
    };
    let areaCity = '';
    for (const v of D.venues) {
      if (!(v.near || []).includes(locId)) continue;
      const m = DIST_RE.exec(String(v.address || '').replace(/台/g, '臺'));
      if (!m) continue;
      const city = m[1] || String(v.city || '').replace(/台/g, '臺');
      areaCity = areaCity || city;
      if (!l.districts && venueInView(v, view)) add(city, m[2], 1);
    }
    if (l.districts) for (const d of l.districts) add(areaCity, d, 0);  // 依設定的行政區與順序
    const total = m => [...m.values()].reduce((a, b) => a + b, 0);
    return [...by.entries()].sort((a, b) => total(b[1]) - total(a[1]))
      .map(([city, m]) => city + [...m.entries()].sort((a, b) => b[1] - a[1]).map(([d]) => d).join('、')).join('，');
  }
  /* 今天已經結束的場次（沒寫結束時間的，以開始時間為準）：收進「今天稍早已結束」，不算進各處的場數 */
  const isPast = x => x.date === NOW.date && !!(x.end || x.start) && (x.end || x.start) < NOW.time;
  /* 上次更新時「尚未開放」、但報名時間已經到了的場次：當成可報名顯示（是否還有名額以官網為準） */
  function regOpened(x) {
    if (x.status !== 'upcoming' || !x.regStart) return false;
    const d = x.regStart.slice(0, 10), t = x.regStart.slice(11, 16);
    return d < NOW.date || (d === NOW.date && !!t && t <= NOW.time);
  }
  /* 依目前時間更新報名時間已到的場次所屬的狀態分組 */
  function regroup() {
    for (const x of D.events) if (x.status === 'upcoming') x.g = regOpened(x) ? 'avail' : 'upcoming';
  }
  /* 新北親子館的免費入館時段（自由玩）：使用者沒有自己勾選或取消過時，孩子未滿 3 歲才顯示 */
  function autoSpace() {
    if (S.spaceSet) return;
    const baby = !!S.birth && ageMonths(S.birth, NOW.date) < BABY_MONTHS;
    const has = S.kinds.includes('space');
    if (baby && !has) S.kinds = S.kinds.concat('space');
    if (!baby && has) S.kinds = S.kinds.filter(k => k !== 'space');
  }
  /* past：也包含今天已經結束的場次 */
  /* 關鍵字的同義詞：搜「嬰兒」也找得到「嬰幼兒」「寶寶」，搜「故事」也找得到「繪本」；只在輸入的詞剛好是其中一個時使用 */
  const SYNONYMS = [
    ['嬰兒', '嬰幼', '寶寶', '寶貝', 'baby', '新生兒'],
    ['繪本', '故事', '說故事', '共讀', '閱讀'],
    ['音樂', '律動', '唱歌', '歌唱', '兒歌', '樂器', '奧福'],
    ['體能', '運動', '肢體', '感統', '大動作'],
    ['手作', 'diy', '美勞', '勞作', '手工', '黏土'],
    ['英文', '英語', 'english'],
    ['科學', '實驗', 'steam', 'stem'],
    ['烘焙', '料理', '點心', '廚房'],
    ['戲劇', '劇場', '偶戲', '布偶', '說演'],
    ['親職', '教養', '講座', '演講'],
    ['按摩', '撫觸'],
  ];
  const SYN = new Map(SYNONYMS.flatMap(g => g.map(w => [w, g])));
  const termHit = (hay, t) => hay.includes(t) || (SYN.get(t) || []).some(w => hay.includes(w));
  /* 「本週末」：接下來的週六、週日（今天是週六時為今天與明天，今天是週日時只有今天） */
  function weekendDays() {
    const n = dayObj(NOW.date).getDay();
    if (n === 0) return [NOW.date];
    const sat = addDays(NOW.date, 6 - n);
    return [sat, addDays(sat, 1)];
  }
  /* 只看某天（S.day 為日期）或本週末（S.day 為 we） */
  const dayHit = d => (S.day === 'we' ? weekendDays().includes(d) : d === S.day);
  function weekendText() {
    const [a, b] = weekendDays();
    if (!b) return `${md(a)}（日）`;
    return `${md(a)}–${ymd(a)[1] === ymd(b)[1] ? ymd(b)[2] : md(b)}`;
  }
  function matches(x, { loc = true, day = true, view = S.view, venue = true, past = false } = {}) {
    if (x.paid !== paidView(view)) return false;
    if (x.date < NOW.date) return false;
    if (!past && isPast(x)) return false;
    // 只看收藏：不套用地點、場館、狀態、類型、年齡、關鍵字與期間；只看某天、本週末照樣套用
    if (S.fav) return FAV.has(x.id) && (!day || !S.day || dayHit(x.date));
    if (day) {
      if (S.day) { if (!dayHit(x.date)) return false; } else if (x.date > END) return false;
    }
    if (loc && !nearHit(x.near)) return false;
    if (venue && S.venue && x.venueId !== S.venue) return false;
    if (!S.groups.includes(x.g)) return false;
    if (!S.kinds.includes(x.k)) return false;
    if (S.free && x.fee !== 0) return false;
    if (!ageOk(x)) return false;
    if (Q.length && !Q.every(t => termHit(x.hay, t))) return false;
    return true;
  }
  function ageOk(x) {
    if (!S.birth || x.k === 'adult' || (x.ageMin == null && x.ageMax == null)) return true;
    const a = ageMonths(S.birth, x.date);
    return a >= (x.ageMin ?? 0) && a <= (x.ageMax ?? 999);
  }
  /* 目前分頁的場館：「自費場館」分頁只有自費場館，「親子館與圖書館」分頁是其他場館 */
  const venueInView = (v, view = S.view) => (v.type === 'paid') === paidView(view);
  function venuesInScope(ignoreVenue) {
    return D.venues.filter(v => venueInView(v) && nearHit(v.near) && (ignoreVenue || !S.venue || v.id === S.venue));
  }

  /* ---------- rendering ---------- */
  function render() {
    const spot = focusSpot();
    END = S.range === 'all' ? '9999-12-31' : addDays(NOW.date, Number(S.range) - 1);
    Q = S.q.trim().toLowerCase().split(/\s+/).filter(Boolean);
    XQ = S.xq.trim().toLowerCase().split(/\s+/).filter(Boolean);
    // 收藏的新北活動不在目前的資料裡時（例如收藏了自由玩時段、之後取消勾選），也讀取入館時段
    if (S.kinds.includes('space') || (D.spaces === 'none' && missingFavs().some(isNtpcId))) ensureSpaces();
    regroup();
    current = D.events.filter(x => matches(x));
    pastToday = S.day && !dayHit(NOW.date) ? [] : D.events.filter(x => isPast(x) && matches(x, { past: true }));
    const act = isAct(S.view);
    document.documentElement.dataset.view = act ? 'events' : 'expo';  // 由 CSS 切換顯示的區塊
    document.documentElement.dataset.tab = S.view;  // 兩個活動分頁各自的說明文字
    document.documentElement.dataset.sub = S.sub;  // 活動（展覽）排程或場館資訊
    document.documentElement.classList.add('ready');
    document.title = S.view === 'events' ? TITLE : `${viewName(S.view)}｜${TITLE}`;
    // 活動分頁的場館資訊沒有其他主要區塊（活動排程收起），周邊場館就是這個畫面的主要內容
    const vband = $('#vband');
    if (act && S.sub === 'venues') vband.setAttribute('role', 'main'); else vband.removeAttribute('role');
    renderSkip();
    if (!act) ensureExpo();
    renderMeta();
    renderViews();
    if (act) {
      renderKinds();
      renderSubs();
      placePanels();
      renderFilterSummary();
      renderLocs();
      renderStrip();
      renderActive();
      renderList();
      renderReminders();
      renderClosures();
      renderVenues();
    } else {
      renderSubs();
      placePanels();
      renderExpo();
      renderClosures();
      renderVenues();
    }
    renderFavBtn();
    restoreFocus(spot);
    saveState();
    syncHash();
  }

  /* 網址記住「只看某天」（用 replaceState，不新增瀏覽紀錄）。原本的網址沒有地點時只加 ?day=，不把記住的地點寫進網址 */
  function syncHash() {
    if (!isAct(S.view)) return;
    const raw = location.hash.slice(1);
    const path = raw.split('?')[0];
    const want = (path ? actHash(S.view, S.loc, S.sub, '') : '') + (S.day ? `?day=${S.day}` : '');
    if (want === raw) return;
    history.replaceState(history.state, '', want ? `#${want}` : location.pathname + location.search);
  }
  /* 重新畫日期、地點、分頁與切換列（整列換掉）時，鍵盤焦點留在同一個位置的按鈕上，不會跳回頁首 */
  const KEEP_FOCUS = ['strip', 'locs', 'views', 'seg'];
  function focusSpot() {
    const a = document.activeElement, box = a && a.parentElement;
    return box && KEEP_FOCUS.includes(box.id) ? { box: box.id, i: [...box.children].indexOf(a) } : null;
  }
  function restoreFocus(spot) {
    if (!spot) return;
    const el = document.getElementById(spot.box).children[spot.i];
    if (el && document.activeElement !== el) el.focus({ preventScroll: true });
  }
  /* 「跳到…」連結（按 Tab 第一個出現）：跳過分頁、地點與日期，直接到目前畫面的列表 */
  const skipTarget = () => (S.sub === 'venues' ? $('#ven-h') : isAct(S.view) ? $('#results') : $('#x-h'));
  function renderSkip() {
    const a = $('#skip');
    a.textContent = S.sub === 'venues' ? '跳到場館資訊' : isAct(S.view) ? '跳到活動列表' : '跳到展覽列表';
    a.setAttribute('href', `#${skipTarget().id}`);
  }
  /* 跳到某個標題：焦點移到標題上（之後按 Tab 從那裡繼續），畫面捲到標題 */
  function jumpTo(el, smooth) {
    el.focus({ preventScroll: true });
    el.scrollIntoView({ behavior: smooth && !reduceMotion ? 'smooth' : 'auto', block: 'start' });
  }

  function renderViews() {
    // 手機四個分頁排成一列，只寫「226 場」「28 檔」（.lg 的字只在較寬的畫面顯示）
    const unit = `檔<span class="lg">${S.xall ? '展覽' : '親子展覽'}</span>`;
    const xsub = tab => (D.expo.loading ? '讀取中…' : D.expo.error ? '<span class="lg">暫時</span>無法載入' : `${num(expoCount(tab))} ${unit}`);
    // 兩個活動分頁：目前的分頁用畫面上的活動數，另一個分頁用同樣的篩選條件計算（不套用「只看這館」）
    const acts = id => num(S.view === id ? current.length : D.events.filter(x => matches(x, { view: id, venue: false })).length);
    const act = id => `${acts(id)} 場<span class="lg">活動</span>`;
    const sub = { events: act('events'), paid: act('paid'), expo: xsub('expo'), art: xsub('art') };
    $('#views').innerHTML = VIEWS.map(v => {
      const on = S.view === v.id;
      const href = `#${isAct(v.id) ? actHash(v.id) : expoHash(v.id)}`;  // 換分頁時保留地點與排程／場館資訊
      return `<a class="view${on ? ' on' : ''}" href="${esc(href)}"${on ? ' aria-current="page"' : ''}><b>${esc(v.name)}</b><small>${sub[v.id]}</small></a>`;
    }).join('');
  }

  function renderMeta() {
    const g = D.generatedAt ? new Date(D.generatedAt) : null;
    const stamp = g && !isNaN(g) ? fmtStamp(D.generatedAt) : '未知';
    const expoN = D.expo.loading ? '、展覽讀取中' : D.expo.error ? '' : `、${num(D.expo.list.filter(x => !x.end || x.end >= NOW.date).length)} 檔展覽`;
    setHTML($('#meta'), `<span><span class="lg">資料</span>更新：<b>${esc(stamp)}</b></span><span>${num(D.activityCount)} 筆活動、${num(D.venues.length)} 個場館${expoN}</span>`);
    const alerts = [], line = t => `<p class="alert" role="status">${esc(t)}</p>`;
    if (g && !isNaN(g)) {
      const hours = (Date.now() - g.getTime()) / 36e5;
      if (hours > 36) alerts.push(line(`資料已 ${Math.floor(hours / 24)} 天未更新，可能是自動更新暫停。名額與狀態請以官方網站為準。`));
    }
    // 只提醒目前分頁與地點（展覽分頁為縣市）用到的來源：依各來源的場館與活動所在的分頁與地點；
    // 沒有場館與活動可對照的來源（國定假日、讀取失敗而且沒有舊資料）依來源所屬的分頁
    const act = isAct(S.view);
    const place = act ? (S.loc === 'all' ? '' : S.loc) : S.xcity;
    const scope = act ? D.scope : D.expo.scope;
    const here = id => {
      const sc = scope[id];
      if (!sc) return act ? PAID_SOURCES.includes(id) === paidView() : true;
      return sc.tabs.has(S.view) && (!place || sc.places.has(place));
    };
    const mine = Object.entries(act ? D.sources : D.expo.sources).filter(([id]) => here(id)).map(([, s]) => s);
    const bad = mine.filter(s => !s.ok && s.error !== 'skipped');
    const kept = bad.filter(s => !s.withheld);
    if (kept.length) {
      // 來源名稱很長，手機只顯示一行，點開才列出是哪些來源，日期列與地圖才不會被往下推
      const names = esc(kept.map(s => s.label).join('、'));
      alerts.push(`<p class="alert lg" role="status">部分來源本次未更新，暫時顯示上次取得的資料：${names}。</p>` +
        `<details class="alert sm"><summary>部分來源本次未更新，暫用上次的資料</summary><p>${names}</p></details>`);
    }
    // 不沿用舊資料的來源（文化部資料不完整時）：顯示該來源自己的說明
    for (const s of bad) if (s.withheld) alerts.push(line(s.notice || `${s.label}暫時無法更新，暫不列出。`));
    setHTML($('#alerts'), alerts.join(''));
    // 記住提醒的高度：下次打開時，index.html 在資料載入前先留好這個高度，提醒出現時下方內容不會被往下推
    const ah = $('#alerts').offsetHeight;
    if (ah !== alertsHeight) {
      alertsHeight = ah;
      try { localStorage.setItem(ALERTS_H, String(ah)); } catch (e) { /* 無法使用 localStorage */ }
    }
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

  /* 「活動排程｜場館資訊」切換列（展覽分頁為「展覽排程｜場館資訊」）：排程的數字與清單相同，場館資訊為卡片的館數 */
  function renderSubs() {
    const act = isAct(S.view);
    const wait = D.expo.loading ? '讀取中…' : D.expo.error ? '—' : '';
    const count = act
      ? { list: `${num(current.length)} 場`, venues: `${num(venuesInScope(true).length)} 間` }
      : { list: wait || `${num(D.expo.list.filter(x => expoMatches(x, S.view)).length)} 檔`, venues: wait || `${num(expoVenues().length)} 館` };
    $('#seg').innerHTML = SUBS.map(t => {
      const on = S.sub === t.id;
      return `<a class="sub" data-sub="${t.id}" href="#${esc(subHash(t.id))}"${on ? ' aria-current="page"' : ''}><b>${esc(act ? t.name : t.expo || t.name)}</b><small>${esc(count[t.id])}</small></a>`;
    }).join('');
  }
  /* 手機與平板（窄畫面）把側欄併入單欄，程式碼裡的順序也要和畫面上的順序相同，
     鍵盤（Tab）與螢幕閱讀器才會依畫面順序讀到各區塊：
     報名提醒：寬畫面在側欄最上面；窄畫面在篩選條件與活動列表之間。
     近期休館：活動排程時在側欄（窄畫面在活動列表後面）；場館資訊時在周邊場館旁（窄畫面在地圖與場館卡片之間） */
  const narrow = window.matchMedia ? window.matchMedia('(max-width: 999px)') : { matches: false };
  const phone = window.matchMedia ? window.matchMedia('(max-width: 600px)') : { matches: false };
  function placePanels() {
    const rm = $('.rm-panel'), side = $('#evview .side');
    if (narrow.matches) { if (rm.previousElementSibling !== $('#fbox')) $('#fbox').after(rm); }
    else if (side.firstElementChild !== rm) side.prepend(rm);
    const cl = $('.cl-panel');
    if (S.sub !== 'venues') { if (cl.parentNode !== side) side.appendChild(cl); }
    else if (narrow.matches) { if (cl.nextElementSibling !== $('#venues')) $('#venues').before(cl); }
    else if (cl.parentNode !== $('#vside')) $('#vside').appendChild(cl);
  }
  /* 從場館資訊回到排程（點「只看這館活動」「免費自由玩時段」或「只看這館展覽」時）；新增一筆瀏覽紀錄，按上一頁可回到場館資訊 */
  function showList() {
    if (S.sub !== 'venues') return;
    S.sub = 'list';
    history.pushState(null, '', `#${subHash('list')}`);
  }
  /* 在畫面下方點切換列時，換到新內容的開頭（切換列固定在畫面上方） */
  function toContentTop() {
    const y = Math.round($('header.top').getBoundingClientRect().bottom + window.scrollY);
    if (window.scrollY > y) window.scrollTo(0, y);
  }

  /* 「類型」只顯示這個分頁有的活動類型；新北入館時段另外讀取，固定在「親子館與圖書館」分頁顯示 */
  let kindsHere = new Set(KINDS);
  function renderKinds() {
    kindsHere = new Set(D.events.filter(x => x.paid === paidView()).map(x => x.k));
    if (!paidView()) kindsHere.add('space');
    for (const el of $$('input[name=k]')) el.closest('label').hidden = !kindsHere.has(el.value);
  }

  /* 篩選條件標題：收合時也看得出套用了哪些和預設不同的條件 */
  function renderFilterSummary() {
    const list = appliedFilters();
    $('#fsum').textContent = list.length ? `已套用 ${list.length} 項：${list.map(f => f.short || f.text).join('、')}` : '未套用';
  }
  /* 預設勾選的類型：孩子未滿 3 歲時也列出新北親子館的免費自由玩時段（見 autoSpace） */
  function defaultKinds() {
    const baby = !!S.birth && ageMonths(S.birth, NOW.date) < BABY_MONTHS;
    return DEFAULTS.kinds.concat(baby ? ['space'] : []);
  }
  /* 勾選和預設不同的地方，例如「已隱藏額滿的場次」「也列出新北親子館免費自由玩時段」；
     名稱和篩選條件裡的勾選項目相同，才找得到對應的選項 */
  function diffText(sel, def, names, here, tail = '') {
    const drop = here.filter(k => !sel.includes(k) && def.includes(k)).map(k => names[k]);
    const add = here.filter(k => sel.includes(k) && !def.includes(k)).map(k => names[k]);
    return [drop.length ? `已隱藏${drop.join('、')}${tail}` : '', add.length ? `也列出${add.join('、')}${tail}` : ''].filter(Boolean).join('，');
  }
  /* 和預設不同的篩選條件（日期、場館、生日、關鍵字、只看免費、期間、狀態、類型）；
     篩選條件標題的「已套用 N 項」與列表上方可一鍵清除的條件按鈕共用 */
  function appliedFilters() {
    const out = [];
    if (S.fav) {  // 只看收藏時不套用其他條件（日期除外），只列出這兩項
      out.push({ key: 'fav', text: '只看收藏' });
      if (S.day) out.push({ key: 'day', text: S.day === 'we' ? `只看本週末 ${weekendText()}` : `只看 ${md(S.day)}（${wd(S.day)}）` });
      return out;
    }
    if (S.day === 'we') out.push({ key: 'day', text: `只看本週末 ${weekendText()}` });
    else if (S.day) out.push({ key: 'day', text: `只看 ${md(S.day)}（${wd(S.day)}）` });
    else if (S.range !== DEFAULTS.range && RANGE_NAMES[S.range]) out.push({ key: 'range', text: RANGE_NAMES[S.range] });
    if (S.venue && D.venueById[S.venue]) out.push({ key: 'venue', text: `只看 ${D.venueById[S.venue].name}` });
    if (S.birth) out.push({ key: 'birth', text: `孩子目前 ${ageLabel(ageMonths(S.birth, NOW.date))}`, short: '依孩子年齡' });
    const q = S.q.trim();
    if (q) out.push({ key: 'q', text: `關鍵字「${q}」` });
    if (S.free) out.push({ key: 'free', text: '只看免費' });
    const g = diffText(S.groups, DEFAULTS.groups, GROUP_NAMES, Object.keys(GROUP_NAMES), '的場次');
    if (g) out.push({ key: 'groups', text: g });
    const k = diffText(S.kinds, defaultKinds(), KIND_NAMES, KINDS.filter(x => kindsHere.has(x)));
    if (k) out.push({ key: 'kinds', text: k });
    return out;
  }

  function renderLocs() {
    const counts = { all: 0 };
    for (const l of D.locs) counts[l.id] = 0;
    for (const x of D.events) {
      if (!matches(x, { loc: false })) continue;
      counts.all++;
      for (const id of x.near) if (id in counts) counts[id]++;
    }
    const items = [{ id: 'all', name: '全部地點' }, ...D.locs];
    const box = $('#locs');
    box.innerHTML = items.map(l => {
      const on = S.loc === l.id;
      // 地點的完整名稱後面加上場館所在的行政區（名稱已列出行政區的臺中市區除外）
      const dists = l.id === 'all' || l.districts ? '' : locDistricts(l.id);
      const title = `${l.fullName || l.name}${dists ? `，場館位在${dists}` : ''}`;
      return `<a class="loc${on ? ' on' : ''}" href="#${esc(actHash(S.view, l.id))}"${on ? ' aria-current="page"' : ''} title="${esc(title)}"><span>${esc(l.name)}</span><b>${num(counts[l.id] || 0)}</b></a>`;
    }).join('');
    // 手機上地點排成一列可橫向捲動：換了地點（或剛打開網頁）時，把選取的地點捲進畫面
    if (shownLoc !== S.loc) { shownLoc = S.loc; reveal(box, $('.loc.on', box)); }
  }
  let shownLoc = '';
  /* 可橫向捲動的一列：項目不在這一列看得到的範圍內時，只捲動這一列（不捲動整頁），讓項目置中 */
  function reveal(box, el) {
    if (!el || box.scrollWidth <= box.clientWidth) return;
    const b = box.getBoundingClientRect(), r = el.getBoundingClientRect();
    if (r.left < b.left || r.right > b.right) box.scrollLeft += r.left - b.left - (b.width - r.width) / 2;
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
    // 今天已經結束的場次不算進今天的格子；全部結束時，螢幕閱讀器讀出「今天的活動已結束」
    const doneToday = D.events.some(x => isPast(x) && matches(x, { day: false, past: true }));
    const MAX = 24;  // index.html 的空白日期格也放 24 個圓點，兩邊要一致
    /* 格子裡只放日期數字（月份標在第一天與每月 1 日），窄螢幕也放得下；
       按鈕名稱直接由格子裡的文字組成（看得到的字都會唸出來），螢幕閱讀器另外讀到月份、總場數與休館 */
    $('#strip').innerHTML = days.map((d, i) => {
      const c = by[d];
      const total = c.avail + c.upcoming + c.full + c.ended;
      const kinds = [['d-a', c.avail], ['d-u', c.upcoming], ['d-f', c.full], ['d-e', c.ended]];
      let left = MAX, dots = '';
      for (const [cls, n] of kinds) { const k = Math.min(n, left); dots += `<i class="dot ${cls}"></i>`.repeat(k); left -= k; }
      const extra = total > MAX ? `<em>+${total - MAX}</em>` : '';
      const [, m, day] = ymd(d);
      // 公共親子館多數週一休館；自費場館多半每天營業，不標示
      const mon = !paidView() && dayObj(d).getDay() === 1;
      const note = closed[d] ? `${closed[d].length} 館休館` : (mon ? '週一多數休館' : '');
      const month = i === 0 || day === 1 ? `<span class="mo">${m}月</span>` : `<span class="sr">${m}月</span>`;
      const label = total
        ? `<b>${c.avail}</b><span class="dl"> 可報名</span><span class="sr">，共 ${total} 場</span>`
        : note ? '休館' : `<span aria-hidden="true">—</span><span class="sr">${i === 0 && doneToday ? '今天的活動已結束' : '沒有活動'}</span>`;
      const on = dayHit(d);
      return `<button type="button" class="day${on ? ' on' : ''}${mon ? ' mon' : ''}" data-day="${d}" aria-pressed="${on}">` +
        `<span class="dh">${month}<b>${day}<span class="sr">日</span></b><small>${i === 0 ? '今天' : '週' + wd(d)}</small></span>` +
        `<span class="dots" aria-hidden="true">${dots}${extra}</span>` +
        `<span class="dn">${label}${note ? `<span class="sr">，${esc(note)}</span>` : ''}</span></button>`;
    }).join('');
    // 記住活動最多那天的圓點數（與是否有「+N」）：下次打開同一個分頁與地點時，index.html 的空白日期格放同樣多的圓點，
    // 載入後日期列的高度不變。關鍵字與「只看這館」不會留到下次，套用時不記
    if (!S.q && !S.venue) {
      const totals = days.map(d => { const c = by[d]; return c.avail + c.upcoming + c.full + c.ended; });
      rememberStrip(`${S.view}|${S.loc}`, `${Math.min(MAX, Math.max(...totals))}${totals.some(t => t > MAX) ? '+' : ''}`);
    }
    // 「本週末」按鈕：再按一次取消
    const we = $('#we');
    we.innerHTML = `本週末 <small>${esc(weekendText())}</small>`;
    we.setAttribute('aria-pressed', String(S.day === 'we'));
    we.classList.toggle('on', S.day === 'we');
  }

  function renderActive() {
    // 選了單一地點時，在活動排程的標題下註明這個地點包含哪些行政區（例如「東區」「大安森林公園」）；
    // 只看收藏時不套用地點，改為說明目前查不到的收藏
    const dists = S.fav || S.loc === 'all' ? '' : locDistricts(S.loc);
    const note = $('#locnote');
    note.textContent = S.fav ? missingFavText() : !dists ? '' : isArea(S.loc) ? `${locName(S.loc)}包含${dists}。` : `「${locName(S.loc)}」一帶的場館位在${dists}。`;
    note.hidden = !note.textContent;
    // 每個和預設不同的條件都是一個按鈕，按一下清除；兩項以上（不算生日）時另有「重設篩選」
    const applied = appliedFilters();
    const chips = applied.map(f => `<button type="button" data-clear="${f.key}" aria-label="清除：${esc(f.text)}">${esc(f.text)} ✕</button>`);
    if (!S.birth && !S.fav && current.length) {
      // 有活動時，篩選條件收合（手機預設收合）就提示可以填孩子生日；篩選條件打開時由 CSS 隱藏
      chips.push('<button type="button" class="ask" data-ask="birth">＋ 填孩子生日，只看適合年齡的活動</button>');
    }
    if (applied.filter(f => f.key !== 'birth').length >= 2) chips.push('<button type="button" class="reset" data-clear="all">重設篩選</button>');
    $('#active').innerHTML = chips.join('');
    const c = { avail: 0, upcoming: 0, full: 0, ended: 0 };
    for (const x of current) c[x.g]++;
    const parts = [`${S.fav ? '收藏' : '共'} ${num(current.length)} 場`];
    if (c.avail) parts.push(`可報名 ${num(c.avail)}`);
    if (c.upcoming) parts.push(`尚未開放 ${num(c.upcoming)}`);
    if (c.full) parts.push(`額滿 ${num(c.full)}`);
    if (c.ended) parts.push(`已截止 ${num(c.ended)}`);
    const wait = !S.kinds.includes('space') || paidView() || D.spaces === 'ok' ? ''
      : D.spaces === 'error' ? '（新北親子館免費自由玩時段暫時無法載入）' : '（新北親子館免費自由玩時段讀取中…）';
    $('#summary').textContent = parts.join('，') + wait;
  }

  /* 可以展開的標題，分成幾段：手機上和按鈕排在同一行，寬度不夠時後面的整段收起（例如只留「詳情・行事曆」），不會只顯示半個字 */
  const seg = (...parts) => `<span class="sx">${parts.map(p => `<span>${p}</span>`).join('')}</span>`;
  /* 狀態標籤：手機上放在時間下方的窄欄，太長時只在詞與詞之間換行（「額滿｜可候補」「應已開放｜報名」） */
  const pillText = t => esc(t).replace(/(額滿|開放|事先)(可候補|報名)/g, '$1<wbr>$2');

  function statusText(x) {
    switch (x.status) {
      case 'open': return x.source === 'culture' ? (x.statusText || '售票中') : '報名中';
      case 'upcoming': return regOpened(x) ? '應已開放報名' : x.regStart ? `${fmtDT(x.regStart)} 開放` : '尚未開放';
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
    if (x.status === 'open' || regOpened(x)) return '報名';
    return '官網';
  }

  function detail(x) {
    const rows = [];
    // 場館名稱已顯示在活動列（並連到 Google 地圖）；這裡只補充館內空間或館外地點，名稱重複就不再列出
    const where = x.ven ? x.ven.name : (x.venueName || '');
    if (x.place && !where.includes(x.place)) rows.push(['地點', x.place]);
    if (x.address) rows.push(['地址', x.address]);
    if (x.regStart || x.regEnd) rows.push(['報名期間', `${fmtDT(x.regStart) || '—'} ～ ${fmtDT(x.regEnd) || '—'}`]);
    if (x.speaker && /[\p{L}\p{N}]/u.test(x.speaker)) rows.push([/報名|預約|名額|額滿/.test(x.speaker) ? '說明' : '講師', x.speaker]);
    if (x.condition) rows.push(['說明', x.condition]);
    if (x.status === 'phone' && x.ven && x.ven.phone) rows.push(['電話', x.ven.phone]);
    if (regOpened(x)) rows.push(['提醒', `本站上次更新（${fmtStamp(D.generatedAt)}）時尚未開放報名，現在已過開放時間；是否還有名額請以官網為準`]);
    if (x.stale) rows.push(['提醒', '此來源本次更新失敗，以下為上次成功取得的資料']);
    // 場館的嬰幼兒設施（官方資料寫明的哺乳室、尿布台、寶寶區等，詳細說明在場館資訊的卡片）
    const fac = x.ven ? facNames(x.ven) : [];
    if (fac.length) rows.push(['嬰幼兒設施', `${fac.join('、')}（說明與來源見場館資訊）`]);
    // 加入行事曆、LINE 分享等按鈕在打開「詳情」時才產生（見 fillActs），列表不會因為每場都有按鈕而變大
    return `<details><summary>${seg('詳情', '・行事曆', '・分享')}</summary>${rows.length ? `<dl>${rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${k === '電話' ? telHTML(v) : esc(v)}</dd>`).join('')}</dl>` : ''}` +
      `${x.desc ? `<p class="desc">${esc(x.desc)}</p>` : ''}<div class="acts" data-id="${esc(x.id)}"></div></details>`;
  }

  function row(x) {
    const where = x.ven ? x.ven.name : (x.venueName || '');
    const opened = regOpened(x);
    // 報名時間已到的場次：上次更新時的剩餘名額已經不準，只寫名額
    const left = x.remaining != null && !opened ? Math.max(0, x.remaining) : null;
    const seats = left != null && x.capacity ? `剩 ${left}／${x.capacity} 名` : left != null ? `剩 ${left} 名` : x.capacity ? `名額 ${x.capacity}` : '';
    const tags = [...new Set([x.ageText, x.feeText, seats, x.category && x.category !== x.title ? x.category : '', x.k === 'adult' ? '親職講座' : ''].filter(Boolean))];
    // 有填孩子生日時，沒寫適合年齡的活動照常列出，但標明「未註明年齡」，以免看起來像是適合孩子的年齡
    const noAge = !!S.birth && x.k !== 'adult' && x.ageMin == null && x.ageMax == null && !x.ageText;
    const url = safeUrl(x.url || (x.ven && x.ven.booking) || '');
    const pillAlt = x.g === 'avail' && x.status !== 'open' ? ' alt' : '';
    const pill = `${pillText(statusText(x))}${opened ? '<small>（以官網為準）</small>' : ''}`;
    const fav = FAV.has(x.id);
    return `<article class="ev g-${x.g}${isPast(x) ? ' past' : ''}${x.status === 'cancelled' ? ' cx' : ''}">` +
      `<p class="tm"><b>${esc(x.start || '全天')}</b>${x.end ? `<span>至 ${esc(x.end)}</span>` : ''}</p>` +
      `<div class="bd"><h4>${esc(x.title)}</h4>` +
      `<p class="wh"><span>${linkCell(where, where ? eventVenueMap(x) : '')}</span></p>` +
      `<p class="tg">${noAge ? '<span class="na">未註明年齡</span>' : ''}${tags.map(t => `<span>${esc(t)}</span>`).join('')}${x.stale ? '<span class="stale">上次資料</span>' : ''}</p>` +
      `${detail(x)}</div>` +
      `<div class="st"><span class="pill p-${x.g}${pillAlt}">${pill}</span>` +
      `${url ? `<a class="btn go" href="${esc(url)}" target="_blank" rel="noopener">${goLabel(x)}</a>` : ''}` +
      `<button type="button" class="fav${fav ? ' on' : ''}" data-fav="${esc(x.id)}" aria-pressed="${fav}" aria-label="${esc(`收藏「${x.title}」`)}" title="${fav ? FAV_ON : FAV_OFF}">${STAR}</button></div></article>`;
  }

  function dayHead(d) {
    const rel = diffDays(NOW.date, d);
    const n = perDay[d] || 0;
    return `<h3 class="dayh">${md(d)}<span>星期${wd(d)}</span>${rel <= 2 ? `<em>${relText(d)}</em>` : ''}<small>${num(n)} 場</small></h3>`;
  }
  /* 依日期分組；open 是畫面上最後一組的日期，同一天的活動放在 into，接在那一組後面；
     lead 放在今天那一組的標題下面（今天稍早已結束的場次） */
  function listChunk(items, open, lead = '') {
    let into = '', html = '', cur = open;
    for (const x of items) {
      if (x.date !== cur) {
        if (cur !== open) html += '</div>';
        cur = x.date;
        html += `<div class="dg">${dayHead(cur)}${cur === NOW.date ? lead : ''}`;
      }
      if (cur === open) into += row(x); else html += row(x);
    }
    if (cur !== open) html += '</div>';
    return { into, html };
  }
  /* 今天已經結束的場次：收成一行，點開才列出（預設收合）；all：今天沒有其餘的場次，這一行就代表今天，不另外放日期標題 */
  function pastBox(all) {
    if (!pastToday.length) return '';
    const text = all ? `今天 ${md(NOW.date)} 的活動已結束（${num(pastToday.length)} 場）` : `今天稍早已結束 ${num(pastToday.length)} 場`;
    return `<details class="pastbox"${showPast ? ' open' : ''}><summary><span>${text}</span>` +
      `<span class="pv" aria-hidden="true"></span></summary>${pastToday.map(row).join('')}</details>`;
  }
  function emptyText() {
    const venues = `<a href="#${esc(actHash(S.view, S.loc, 'venues'))}">場館資訊</a>`;
    if (S.fav) {
      const other = favCount(paidView() ? 'events' : 'paid');
      const elsewhere = other ? `另有 ${num(other)} 場收藏在「${viewName(paidView() ? 'events' : 'paid')}」分頁。` : '';
      return `<p class="empty">${S.day ? '這一天沒有收藏的活動。' : '這個分頁還沒有收藏的活動。'}${elsewhere}在活動右側點 ☆ 就能收藏，收藏只存在這台裝置的瀏覽器。</p>`;
    }
    if (S.day === NOW.date && pastToday.length) return `<p class="empty">今天其餘的場次都已結束，可以點上方的日期改看其他天。</p>`;
    // 這個地點完全沒有活動資料（例如臺中市區：各館的活動公布在官網或粉專，本站無法自動讀取）
    if (!S.venue && !D.events.some(x => x.paid === paidView() && nearHit(x.near) && x.date >= NOW.date)) {
      const where = S.loc === 'all' ? '' : `${esc(locName(S.loc))}的`;
      if (paidView()) return `<p class="empty">本站目前沒有${where}自費場館場次資料。自費場館多半沒有固定場次，票價、營業時間與官網請看${venues}。</p>`;
      const why = venuesInScope(true).some(v => v.noEvents) ? '這裡的場館活動公布在各館官網或粉專，本站無法自動讀取。' : '';
      return `<p class="empty">本站沒有${where || '這個分頁的'}活動資料。${why}各館的地址、開放時間與官網連結請看${venues}。</p>`;
    }
    return `<p class="empty">目前沒有符合條件的活動。可以放寬「狀態」「類型」「期間」，清除生日或關鍵字，或改選其他地點。${paidView() ? `自費場館多半沒有固定場次，票價、營業時間與官網請看${venues}。` : `各館的地址、開放時間與官網請看${venues}。`}</p>`;
  }
  function renderList() {
    const box = $('#list');
    perDay = {};
    for (const x of current) perDay[x.date] = (perDay[x.date] || 0) + 1;
    // 今天沒有其餘的場次時，已結束的場次自成一組，放在最前面
    const over = !current.length || current[0].date !== NOW.date;
    const past = pastBox(over);
    const today = past && over ? `<div class="dg">${past}</div>` : '';
    if (!current.length) {
      box.innerHTML = today + emptyText();
      $('#more').hidden = true;
      return;
    }
    box.innerHTML = today + listChunk(current.slice(0, shown), '', past).html;
    updateMore();
  }
  /* 「再顯示」只加上新的活動，不重畫已經顯示的部分 */
  function appendList() {
    const from = Math.min(shown, current.length);
    shown += PAGE;
    const items = current.slice(from, shown);
    if (items.length) {
      const box = $('#list');
      const { into, html } = listChunk(items, from ? current[from - 1].date : '');
      if (into) box.lastElementChild.insertAdjacentHTML('beforeend', into);
      if (html) box.insertAdjacentHTML('beforeend', html);
    }
    updateMore();
  }
  function updateMore() {
    const more = $('#more');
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
      if (!r) map.set(key, (r = { date, time, label, city: v.city || '', venues: [], vens: [], events: [] }));
      if (!r.venues.includes(v.name)) { r.venues.push(v.name); r.vens.push(v); }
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
  /* 場館的官方報名／預約頁；沒有報名網址時改用場館的第一個官方連結 */
  const venueRegUrl = v => safeUrl(v.booking) || (v.links || []).map(l => safeUrl(l.url)).find(Boolean) || '';
  /* 提醒要開的是哪一種頁面（用在連結的說明文字） */
  const pageKind = label => (/預約/.test(label) ? '預約頁' : /報名/.test(label) ? '報名頁' : '官方頁面');
  /* 報名提醒要開的官方頁：
     1. 提醒裡的活動都在同一個報名頁（例如同一活動的多個場次）→ 該活動的報名頁
     2. 只有一館，或各館共用同一個報名頁 → 該館的報名頁（同一館的多個活動也開這裡）
     3. 各館的報名頁不同 → 第一場活動（沒有活動時為第一館）的報名頁，各館名稱另外連到各館的報名頁 */
  function remindTarget(r) {
    const kind = pageKind(r.label);
    const evUrls = [...new Set(r.events.map(x => safeUrl(x.url)))];
    if (r.events.length && evUrls.length === 1 && evUrls[0]) return { url: evUrls[0], what: `「${r.events[0].title}」的${kind}` };
    const venUrls = [...new Set(r.vens.map(venueRegUrl))];
    if (venUrls.length === 1 && venUrls[0]) {
      return { url: venUrls[0], what: r.vens.length === 1 ? `${r.vens[0].name}的${kind}` : `${kind}（${nameList(r.venues)}）` };
    }
    const x = r.events.find(e => safeUrl(e.url || e.ven.booking));
    if (x) return { url: safeUrl(x.url || x.ven.booking), what: `「${x.title}」的${kind}` };
    const v = r.vens.find(venueRegUrl);
    return v ? { url: venueRegUrl(v), what: `${v.name}的${kind}` } : null;
  }
  /* 報名提醒的館名：各館的報名頁不同時，館名各自連到該館的報名頁 */
  function remindVenues(r) {
    if (r.vens.length < 2 || new Set(r.vens.map(venueRegUrl)).size < 2) return esc(nameList(r.venues));
    const kind = pageKind(r.label);
    const shown = r.vens.length > 4 ? r.vens.slice(0, 3) : r.vens;
    const html = shown.map(v => {
      const u = venueRegUrl(v);
      return u ? `<a href="${esc(u)}" target="_blank" rel="noopener" title="${esc(`開啟${v.name}的${kind}`)}">${esc(v.name)}</a>` : esc(v.name);
    }).join('、');
    return r.vens.length > 4 ? `${html} 等 ${r.vens.length} 館` : html;
  }

  let remindList = [];  // 畫面上的報名提醒（「＋加入行事曆」按鈕用）
  function renderReminders() {
    const list = reminders();
    remindList = list;
    // 先顯示幾項：手機與平板 3 項（排在活動列表前面，預設收合、點開才看得到）、電腦 6 項
    const base = narrow.matches ? 3 : 6;
    const limit = showAllReminders ? list.length : base;
    $('#remind').innerHTML = list.length ? list.slice(0, limit).map((r, i) => {
      const rel = diffDays(NOW.date, r.date);
      const evs = r.events;
      const sample = evs.length ? `已公告 ${num(evs.length)} 場，例如「${evs[0].title}」` : '';
      // 「活動報名開放」等字樣連到官方報名頁（見 remindTarget）
      const t = remindTarget(r);
      const tip = t ? `${r.label}：開啟${t.what}` : '';
      const label = t
        ? `<a class="rl" href="${esc(t.url)}" target="_blank" rel="noopener" title="${esc(tip)}" aria-label="${esc(tip)}">${esc(r.label)}</a>`
        : `<span>${esc(r.label)}</span>`;
      // 「＋加入行事曆」：Android 開啟 Google 日曆，其他裝置下載行事曆檔（.ics），報名時間前 10 分鐘提醒
      const what = `${md(r.date)}${r.time ? ` ${r.time}` : ''}的${r.label}`;
      const cal = ANDROID
        ? `<a class="rcal" href="${esc(gcalUrl(remindEvent(r)))}" target="_blank" rel="noopener" aria-label="${esc(`把${what}加入 Google 日曆`)}">＋加入行事曆</a>`
        : `<button type="button" class="rcal" data-rcal="${i}" aria-label="${esc(`把${what}加入行事曆`)}">＋加入行事曆</button>`;
      return `<li class="rm"><p class="rd"><b>${md(r.date)}</b><small>星期${wd(r.date)}</small></p><div>` +
        `<p class="rt">${r.time ? `<time>${esc(r.time)}</time>` : ''}${label}<span class="rel${rel <= 1 ? ' soon' : ''}">${relText(r.date)}</span></p>` +
        `<p class="rv">${esc(r.city ? r.city + '：' : '')}${remindVenues(r)}</p>${sample ? `<p class="re">${esc(sample)}</p>` : ''}<p class="rx">${cal}</p></div></li>`;
    }).join('') : '<li class="empty">未來 5 週沒有已知的報名時間。</li>';
    const btn = $('#rm-more');
    btn.hidden = list.length <= base;
    btn.textContent = showAllReminders ? '收合' : `顯示其餘 ${list.length - base} 項`;
    const next = list.find(r => /報名|預約/.test(r.label));
    const nx = $('#next');
    nx.textContent = next ? `下一波報名：${md(next.date)}（${wd(next.date)}）${next.time || ''} ${nameList(next.venues)}` : '';
    nx.title = nx.textContent;  // 寬度不夠時以「…」截斷，滑鼠移上去可看完整內容
    // 收合時（手機與平板預設收合）標題列寫出最近一次開放報名的時間；沒有報名時間時寫最近的一項（例如公告下月行事曆）
    const first = next || list[0];
    setHTML($('#rm-next'), !first ? '未來 5 週沒有已知的時間'
      : `${md(first.date)}（${wd(first.date)}）${esc(next ? first.time || '' : first.label)} <span class="rel${diffDays(NOW.date, first.date) <= 1 ? ' soon' : ''}">${relText(first.date)}</span>`);
  }

  /* ---------- 收藏、加入行事曆與分享 ----------
     收藏只存在這台裝置的瀏覽器（localStorage），不會傳到任何地方；行事曆檔（.ics）、Google 日曆與 LINE 的連結都在瀏覽器裡產生，
     只有按下按鈕時才會下載檔案或開啟 Google 日曆、LINE。分享的網址不含地點（只有網站首頁） */
  const STAR = '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M12 3.3l2.6 5.4 5.9.8-4.3 4.1 1.1 5.9L12 16.6l-5.3 2.9 1.1-5.9-4.3-4.1 5.9-.8z"/></svg>';
  const FAV_ON = '已收藏（再按一次取消）', FAV_OFF = '收藏';
  const ANDROID = /Android/i.test(navigator.userAgent);
  const IOS = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  const SITE = location.origin + location.pathname;
  function loadFavs() {
    let saved = {};
    try { saved = JSON.parse(localStorage.getItem(FAV_STORE) || '{}') || {}; } catch (e) { saved = {}; }
    // 日期已過的收藏不再保留
    return new Map(Object.entries(saved).filter(([id, d]) => id && typeof d === 'string' && d >= NOW.date));
  }
  function saveFavs() {
    try { localStorage.setItem(FAV_STORE, JSON.stringify(Object.fromEntries(FAV))); } catch (e) { /* 無法使用 localStorage */ }
  }
  const eventById = id => D.events.find(x => x.id === id);
  /* 某個分頁還沒結束的收藏場數 */
  const favCount = view => D.events.filter(x => FAV.has(x.id) && x.paid === paidView(view) && x.date >= NOW.date && !isPast(x)).length;
  /* 收藏了、但目前資料裡沒有的活動：來源暫時無法更新（文化部親子展演常在清晨到中午缺漏）或官網已移除。
     收藏保留到活動日期過後，資料恢復就會再列出 */
  const missingFavs = () => [...FAV.keys()].filter(id => !eventById(id));
  const isNtpcId = id => id.startsWith('nt-');  // 新北市親子館的活動與入館時段（spaces.json 只有這一種）
  function missingFavText() {
    const n = missingFavs().filter(id => (!S.day || dayHit(FAV.get(id))) && !(isNtpcId(id) && D.spaces === 'loading')).length;
    return n ? `另有 ${num(n)} 場收藏目前查不到（官方資料暫時缺漏，或活動已從官網移除）。收藏會保留，資料恢復後自動列出。` : '';
  }
  function renderFavBtn() {
    const b = $('#favs');
    b.querySelector('small').textContent = num(favCount('events') + favCount('paid') + missingFavs().length);  // 還沒結束的收藏
    b.setAttribute('aria-pressed', String(!!S.fav));
    b.classList.toggle('on', !!S.fav);
  }
  function toggleFav(id) {
    const x = eventById(id);
    const on = !FAV.has(id);
    if (on && !x) return;
    if (on) FAV.set(id, x.date); else FAV.delete(id);
    saveFavs();
    for (const b of $$('#list [data-fav]')) {
      if (b.dataset.fav !== id) continue;
      b.classList.toggle('on', on);
      b.setAttribute('aria-pressed', String(on));
      b.title = on ? FAV_ON : FAV_OFF;
    }
    renderFavBtn();
    toast(!on ? '已取消收藏。' : FAV.size === 1 ? '已收藏（只存在這台裝置）。按上方的「收藏」可以只看收藏的活動。' : '已收藏。');
  }

  /* 臺灣時間（UTC+8，沒有日光節約時間）→ 行事曆用的 UTC 時間，例如 2026-12-25 10:00 → 20261225T020000Z */
  function utcStamp(date, time) {
    const [y, m, d] = ymd(date), [hh, mm] = time.split(':').map(Number);
    return new Date(Date.UTC(y, m - 1, d, hh - 8, mm)).toISOString().replace(/\.\d+/, '').replace(/[-:]/g, '');
  }
  const addMinutes = (time, n) => {
    const [hh, mm] = time.split(':').map(Number), t = Math.min(hh * 60 + mm + n, 23 * 60 + 59);
    return `${String(Math.floor(t / 60)).padStart(2, '0')}:${String(t % 60).padStart(2, '0')}`;
  };
  const endOf = ev => (ev.end && ev.end > ev.start ? ev.end : addMinutes(ev.start, 60));
  const placeOf = x => (x.ven ? x.ven.name : (x.venueName || ''));
  const addrOf = x => x.address || (x.ven && x.ven.address) || '';
  const pageOf = x => safeUrl(x.url || (x.ven && x.ven.booking) || '');
  /* 活動本身：前 1 小時提醒 */
  function calEvent(x) {
    const w = placeOf(x), a = addrOf(x), url = pageOf(x);
    const desc = [w && a && !a.includes(w) ? `${w}（${a}）` : w || a, [x.ageText, x.feeText].filter(Boolean).join('｜'),
      x.regStart || x.regEnd ? `報名期間：${fmtDT(x.regStart) || '—'} ～ ${fmtDT(x.regEnd) || '—'}` : '',
      url ? `官方頁面：${url}` : '', '活動內容與時間以官網公告為準。'].filter(Boolean).join('\n');
    return { uid: `${x.id}@daycare`, date: x.date, start: x.start || '', end: x.end || '', title: x.title,
      where: [w, a].filter(Boolean).join(' '), desc, url, alarm: x.start ? '-PT1H' : '' };
  }
  /* 報名開始（還沒開放報名、而且知道開放時間的場次）：前 10 分鐘提醒 */
  function regEvent(x) {
    if (x.status !== 'upcoming' || !x.regStart || regOpened(x)) return null;
    const date = x.regStart.slice(0, 10), time = x.regStart.slice(11, 16);
    if (!/^\d{2}:\d{2}$/.test(time) || date < NOW.date) return null;
    const url = pageOf(x);
    const desc = [`活動：${md(x.date)}（${wd(x.date)}）${x.start ? ` ${x.start}` : ''} ${placeOf(x)}`, url ? `報名頁面：${url}` : '',
      '名額有限，請準時報名；報名方式以官網公告為準。'].filter(Boolean).join('\n');
    return { uid: `${x.id}-reg@daycare`, date, start: time, end: addMinutes(time, 15), title: `報名開始：${x.title}`,
      where: placeOf(x), desc, url, alarm: '-PT10M' };
  }
  /* 報名提醒（可能是多館同一時間開放）：前 10 分鐘提醒 */
  function remindEvent(r) {
    const t = remindTarget(r);
    const names = nameList(r.venues);
    const desc = [r.events.length ? `已公告 ${r.events.length} 場，例如「${r.events[0].title}」` : '', t ? `官方頁面：${t.url}` : '',
      '依各館公告的報名規則推算，以官網公告為準。'].filter(Boolean).join('\n');
    let h = 0;
    for (const c of `${r.label}|${r.venues.join('、')}`) h = (h * 31 + c.codePointAt(0)) >>> 0;
    return { uid: `remind-${r.date}-${(r.time || 'day').replace(':', '')}-${h.toString(36)}@daycare`, date: r.date, start: r.time || '',
      end: r.time ? addMinutes(r.time, 15) : '', title: `${r.label}：${names}`, where: names, desc, url: t ? t.url : '', alarm: r.time ? '-PT10M' : '' };
  }
  /* 行事曆檔（iCalendar）：特殊字元跳脫，每行最多 75 位元組（UTF-8），續行以空白開頭 */
  const icsText = v => String(v || '').replace(/\\/g, '\\\\').replace(/;/g, '\\;').replace(/,/g, '\\,').replace(/\r?\n/g, '\\n');
  function icsFold(line) {
    const out = [];
    let cur = '', bytes = 0;
    for (const ch of line) {
      const cp = ch.codePointAt(0), b = cp < 0x80 ? 1 : cp < 0x800 ? 2 : cp < 0x10000 ? 3 : 4;
      if (bytes + b > (out.length ? 74 : 75)) { out.push(cur); cur = ''; bytes = 0; }
      cur += ch;
      bytes += b;
    }
    out.push(cur);
    return out.join('\r\n ');
  }
  function icsFile(evs) {
    const now = new Date().toISOString().replace(/\.\d+/, '').replace(/[-:]/g, '');
    const lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//daycare//親子活動追蹤//ZH', 'CALSCALE:GREGORIAN', 'METHOD:PUBLISH'];
    for (const ev of evs) {
      lines.push('BEGIN:VEVENT', `UID:${ev.uid}`, `DTSTAMP:${now}`);
      if (ev.start) lines.push(`DTSTART:${utcStamp(ev.date, ev.start)}`, `DTEND:${utcStamp(ev.date, endOf(ev))}`);
      else lines.push(`DTSTART;VALUE=DATE:${ev.date.replace(/-/g, '')}`, `DTEND;VALUE=DATE:${addDays(ev.date, 1).replace(/-/g, '')}`);
      lines.push(`SUMMARY:${icsText(ev.title)}`);
      if (ev.where) lines.push(`LOCATION:${icsText(ev.where)}`);
      if (ev.desc) lines.push(`DESCRIPTION:${icsText(ev.desc)}`);
      if (ev.url) lines.push(`URL:${ev.url}`);
      if (ev.alarm) lines.push('BEGIN:VALARM', 'ACTION:DISPLAY', `DESCRIPTION:${icsText(ev.title)}`, `TRIGGER:${ev.alarm}`, 'END:VALARM');
      lines.push('END:VEVENT');
    }
    lines.push('END:VCALENDAR');
    return lines.map(icsFold).join('\r\n') + '\r\n';
  }
  function downloadIcs(evs) {
    // 檔名只用英數字（例如 daycare-20261226-1000.ics）：部分瀏覽器遇到中文檔名會改成沒有副檔名的「download」
    const ev = evs[0];
    const name = `daycare-${ev.date.replace(/-/g, '')}${ev.start ? `-${ev.start.replace(':', '')}` : ''}.ics`;
    const url = URL.createObjectURL(new Blob([icsFile(evs)], { type: 'text/calendar;charset=utf-8' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
    toast(IOS ? '已下載行事曆檔：請到 Safari 的「下載項目」點開檔案，再按「加入」。' : '已下載行事曆檔（.ics），打開檔案即可加入行事曆。');
  }
  /* Google 日曆的新增活動頁（Android 的「加入行事曆」使用） */
  function gcalUrl(ev) {
    const day = d => d.replace(/-/g, '');
    const dates = ev.start ? `${utcStamp(ev.date, ev.start)}/${utcStamp(ev.date, endOf(ev))}` : `${day(ev.date)}/${day(addDays(ev.date, 1))}`;
    const q = new URLSearchParams({ action: 'TEMPLATE', text: ev.title, dates, details: ev.desc, location: ev.where, ctz: 'Asia/Taipei' });
    return `https://calendar.google.com/calendar/render?${q}`;
  }
  /* 分享的文字：活動名稱、時間、地點、年齡與費用、報名、官方頁面；網址只放網站首頁（不含地點） */
  function shareText(x) {
    const w = placeOf(x), a = addrOf(x), url = pageOf(x);
    const reg = x.status === 'upcoming' && x.regStart && !regOpened(x) ? `報名：${fmtDT(x.regStart)} 開放` : `狀態：${statusText(x)}`;
    return [`【親子活動】${x.title}`, `時間：${md(x.date)}（${wd(x.date)}）${x.start ? ` ${x.start}${x.end ? `–${x.end}` : ''}` : ''}`,
      w || a ? `地點：${w}${a && !a.includes(w) ? `（${a}）` : ''}` : '', [x.ageText, x.feeText].filter(Boolean).join('｜'), reg,
      url ? `官方頁面：${url}` : '', `（來自「親子活動追蹤」${SITE}）`].filter(Boolean).join('\n');
  }
  async function copyText(text) {
    try { await navigator.clipboard.writeText(text); return true; } catch (e) { /* 改用舊的複製方式 */ }
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.cssText = 'position:fixed;top:0;left:0;opacity:0';
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
    ta.remove();
    return ok;
  }
  async function shareEvent(x) {
    const text = shareText(x);
    if (navigator.share) {
      try { await navigator.share({ title: x.title, text }); } catch (e) { /* 取消分享 */ }
      return;
    }
    toast(await copyText(text) ? '已複製活動資訊，可以貼到 LINE 或訊息。' : '無法複製，請改用「LINE 分享」。');
  }
  /* 打開「詳情」時才產生的按鈕：加入行事曆（Android 開啟 Google 日曆，其他裝置下載 .ics）、報名開始提醒、LINE 分享、其他分享方式 */
  function fillActs(box) {
    const x = eventById(box.dataset.id);
    if (!x) return;
    const reg = regEvent(x);
    const cal = (ev, label, what) => (ANDROID
      ? `<a class="btn small" href="${esc(gcalUrl(ev))}" target="_blank" rel="noopener">${label}</a>`
      : `<button type="button" class="btn small" data-ics="${esc(x.id)}" data-what="${what}">${label}</button>`);
    const line = `https://line.me/R/share?text=${encodeURIComponent(shareText(x))}`;
    box.innerHTML = cal(calEvent(x), '加入行事曆', 'event') + (reg ? cal(reg, `報名開始提醒（${fmtDT(x.regStart)}）`, 'reg') : '') +
      `<a class="btn small line" href="${esc(line)}" target="_blank" rel="noopener">LINE 分享</a>` +
      `<button type="button" class="btn small" data-share="${esc(x.id)}">${navigator.share ? '其他分享方式' : '複製活動資訊'}</button>`;
  }
  let toastTimer = 0;
  function toast(text) {
    const el = $('#toast');
    el.textContent = text;
    el.classList.add('on');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.classList.remove('on'); el.textContent = ''; }, 6000);
  }

  /* 休館原因改成白話，保留官方用語：「培力日」→「培力日休館（館方人員培訓）」、「換展日（上午）」→「換展日上午休館（更換館內布置）」 */
  const CLOSURE_WORDS = [
    [/^培力日(?:休館)?$/, '培力日休館（館方人員培訓）'],
    [/^換展日(?:休館)?$/, '換展日休館（更換館內布置）'],
    [/^卸、?佈展(?:休館)?$/, '卸展、布展休館（更換展覽）'],
    [/^休館日?$/, '休館'],
  ];
  function closureText(text) {
    let t = String(text || '');
    const part = /（(上午|下午)）$/.exec(t);
    if (part) t = t.slice(0, part.index);
    for (const [re, plain] of CLOSURE_WORDS) if (re.test(t)) { t = plain; break; }
    // 只有上午或下午休館：「換展日上午休館（…）」「上午休館」
    return part ? (t === '休館' ? `${part[1]}休館` : t.replace('休館', `${part[1]}休館`)) : t;
  }
  function renderClosures() {
    if (!isAct(S.view) && (D.expo.loading || D.expo.error)) {
      const wait = D.expo.loading ? '讀取中…' : '展覽資料暫時無法載入。';
      $('#closures').innerHTML = `<li><b>—</b><span>${wait}</span></li>`;
      $('#cl-next').textContent = wait;
      return;
    }
    const to = addDays(NOW.date, 30);
    const by = closuresByDay(isAct(S.view) ? venuesInScope(false) : expoVenues(), NOW.date, to);
    const days = Object.keys(by).sort();
    // 收合時（手機與平板預設收合）標題列寫出最近一次休館的日期與館數；展開後全部列出
    $('#cl-next').textContent = days.length ? `${md(days[0])}（${wd(days[0])}）${num(new Set(by[days[0]].map(c => c.v.id)).size)} 館` : '未來 30 天沒有公告';
    $('#closures').innerHTML = days.length ? days.map(d => {
      const groups = {};
      for (const { v, text } of by[d]) (groups[closureText(text)] = groups[closureText(text)] || []).push(v.name);
      const lines = Object.entries(groups).map(([t, names]) => `${esc(t)}：${esc(nameList(names))}`).join('<br>');
      return `<li><b>${md(d)}</b><span>星期${wd(d)}<br>${lines}</span></li>`;
    }).join('') : '<li><b>—</b><span>未來 30 天沒有公告的特別休館日。</span></li>';
  }

  /* ---------- 哪天開放 ----------
     依各館公告的每週開放日（openDays，0 為星期日）、只開上午或下午的星期（halfDays）、國定假日的開放方式
     （onHolidays）與休館日（closures，含 scraper/opendays.py 依公告規則推算的國定假日、除夕等休館日），
     判斷某天（或某天上午、下午）是否開館；不看現在時刻是否在開放時間內。
     沒有開放日資料，或國定假日的開放方式不明時為 unknown（請查官網） */
  const HALF_NAMES = { am: '上午', pm: '下午' };
  const OPEN_DAYS = 60;  // 可以查詢的天數：venues.json 只寫出未來 60 天的國定假日
  function openState(v, d, half = openHalf) {
    const hol = D.holidays[d];
    const c = (v.closures || []).find(x => x.date === d);
    if (c) {
      const text = String(c.text || '');
      if (/上午|下午|中午|晚上|\d{1,2}[:：]\d{2}/.test(text)) {
        // 只有部分時段休館（例如換展日上午、投票日上午）：整天無法判斷；
        // 選了上午或下午，而且公告只寫其中一個時段時，那個時段休館，另一個時段照一般規則判斷
        const only = /中午|晚上|\d{1,2}[:：]\d{2}/.test(text) ? '' : /上午/.test(text) && !/下午/.test(text) ? 'am' : /下午/.test(text) && !/上午/.test(text) ? 'pm' : '';
        if (!half || !only) return { s: 'unknown', why: closureText(text) };
        if (only === half) return { s: 'closed', why: closureText(text).replace('休館', '') };
      } else {
        // 「行憲紀念日休館」→「行憲紀念日」、「培力日」→「培力日（館方人員培訓）」；只寫「休館日」時改寫國定假日的名稱（沒有就不另外說明）
        const why = closureText(text).replace(/休館$/, '').replace('休館（', '（');
        return { s: 'closed', why: /^(休館日?|公休日?)?$/.test(why) ? (hol || '') : why };
      }
    }
    if (v.lastOpenDay && d > v.lastOpenDay) return { s: 'closed', why: '已結束營運' };
    if (!Array.isArray(v.openDays)) return { s: 'unknown', why: '本站沒有這館的開放日資料' };
    const n = dayObj(d).getDay();
    const usual = v.openDays.includes(n);
    // 只開上午或只開下午的星期（例如新北市親子館多數週日只開上午）
    const only = (v.halfDays || {})[n];
    const open = why => (half && only && only !== half
      ? { s: 'closed', why: `週${WD[n]}只開${HALF_NAMES[only]}` }
      : { s: 'open', why: [why, !half && only ? `只開${HALF_NAMES[only]}` : ''].filter(Boolean).join('，') });
    if (hol) {
      if (v.onHolidays === 'open') return open(`${hol}照常開放`);
      if (v.onHolidays === 'closed') return { s: 'closed', why: hol };
      if (v.onHolidays !== 'weekly') {
        return { s: 'unknown', why: usual ? `${hol}（國定假日）是否開放不明` : `平常週${WD[n]}不開放，${hol}（國定假日）是否開放不明` };
      }
    }
    return usual ? open('') : { s: 'closed', why: `每週${WD[n]}固定休館` };
  }
  /* 「今天」「明天」，其他日子寫日期與星期 */
  const dayWord = d => (d === NOW.date ? '今天' : d === addDays(NOW.date, 1) ? '明天' : `${md(d)}（${wd(d)}）`);
  function openText(st) {
    const day = dayWord(openDay) + (HALF_NAMES[openHalf] || '');
    return st.s === 'open' ? `${day}開放${st.why ? `（${st.why}）` : ''}`
      : st.s === 'closed' ? `${day}休館${st.why ? `：${st.why}` : ''}` : `${day}開放情形請查官網：${st.why}`;
  }
  /* 場館卡片上的開放狀態（有選日期時） */
  const openLine = v => (!openDay ? '' : (st => `<p class="ost s-${st.s}">${esc(openText(st))}</p>`)(openState(v, openDay)));
  /* 快速選擇的日子：今天、明天，以及接下來的週六、週日（和今天、明天重複的不另外列） */
  function openQuickDays() {
    const days = [NOW.date, addDays(NOW.date, 1)];
    for (let i = 2; i < 9 && days.length < 4; i++) {
      const d = addDays(NOW.date, i), n = dayObj(d).getDay();
      if (n === 6 || n === 0) days.push(d);
    }
    return days;
  }
  /* 「哪天開放」：今天、明天、週六、週日與其他日期，選了日期後可再選上午、下午；以及館數摘要 */
  /* list：畫面上的場館（套用嬰幼兒設施篩選後）；all：篩選前的場館（決定要不要顯示這一區） */
  function renderOpenBar(list, all = list) {
    const bar = $('#vopen');
    bar.hidden = !all.length;
    if (!all.length) return;
    const quick = openQuickDays();
    const row = $('#ob-row');
    // 按鈕只在第一次或換了一天時重畫，之後只更新選取狀態：手機的日期選擇器開著時，日期欄位如果被換掉，選擇器會立刻關閉
    if (row.dataset.days !== quick.join()) {
      const btn = d => {
        const near = d === NOW.date || d === addDays(NOW.date, 1);
        const word = d === NOW.date ? '今天' : near ? '明天' : `週${wd(d)}`;
        return `<button type="button" class="ob" data-open="${d}" aria-label="${word} ${md(d)}${near ? `（${wd(d)}）` : ''}">` +
          `<span class="ot"><span>${word}</span> <span>${md(d)}${near ? `<span class="lg">（${wd(d)}）</span>` : ''}</span></span></button>`;
      };
      // 其他日期：手機與觸控裝置只顯示文字（選了之後改成那天），原生的日期欄位透明地蓋在整個按鈕上；
      // iPhone 的日期欄位沒有值時是空白的，直接顯示會看不出用途。電腦照常顯示日期欄位
      row.innerHTML = '<span class="ob-lab" aria-hidden="true">哪天<wbr>開放</span>' + quick.map(btn).join('') +
        '<label class="ob ob-date"><span class="ot od" aria-hidden="true"><span>其他</span><span>日期</span></span><span class="ot op" aria-hidden="true"></span>' +
        `<input type="date" id="ob-date" aria-label="其他日期" min="${NOW.date}" max="${addDays(NOW.date, OPEN_DAYS - 1)}"></label>`;
      row.dataset.days = quick.join();
    }
    for (const b of $$('[data-open]', row)) {
      b.classList.toggle('on', b.dataset.open === openDay);
      b.setAttribute('aria-pressed', String(b.dataset.open === openDay));
    }
    const other = !!openDay && !quick.includes(openDay);
    const input = $('#ob-date');
    input.parentNode.classList.toggle('on', other);
    $('.op', row).innerHTML = other ? `<span>週${wd(openDay)}</span> <span>${md(openDay)}</span>` : '';
    if (input.value !== openDay) input.value = other ? openDay : '';
    // 時段：選了日期才顯示；重新畫按鈕後，鍵盤焦點留在原來的按鈕上
    const halves = $('#ob-half');
    const half = halves.contains(document.activeElement) ? document.activeElement.dataset.half : null;
    halves.hidden = !openDay;
    halves.innerHTML = !openDay ? '' : '<span class="ob-lab" aria-hidden="true">時段</span>' + [['', '整天'], ['am', '上午'], ['pm', '下午']].map(([h, word]) =>
      `<button type="button" class="ob ob-h${openHalf === h ? ' on' : ''}" data-half="${h}" aria-pressed="${openHalf === h}">${word}</button>`).join('');
    if (half != null && openDay) $(`[data-half="${half}"]`, halves).focus();
    let sum = '';
    if (openDay) {
      const d = openDay, c = { open: 0, closed: 0, unknown: 0 };
      for (const v of list) c[openState(v, d).s]++;
      const hol = D.holidays[d];
      const known = [c.open && `開放 ${c.open} 館`, c.closed && `休館 ${c.closed} 館`].filter(Boolean).join('、');
      const unknown = c.unknown ? `${known ? '，另有 ' : ''}${c.unknown} 館請查官網` : '';
      // 詳細的推算方式寫在頁尾的使用須知。手機只寫館數（排在時段按鈕右邊），推算的說明改放在地圖下方（見 renderVenues）
      sum = `<span class="lg">${md(d)}（${wd(d)}）${HALF_NAMES[openHalf] || ''}${hol ? `（${esc(hol)}）` : ''}：${known}${unknown}。` +
        `依各館公告推算${openHalf ? '' : '，只判斷當天是否開館'}，臨時休館以官網為準。</span>` +
        `<span class="sm">${hol ? `${esc(hol)}：` : ''}${known}${unknown}</span>`;
    }
    $('#ob-sum').innerHTML = sum;
  }

  /* ---------- 周邊場館地圖 ----------
     只畫場館、捷運車站與火車站（路線用淡淡的顏色），不載入第三方地圖圖磚；範圍依畫出的場館位置自動決定，
     不使用任何地點的中心，也不標示距離。捷運資料 assets/mrt.json 由 tools/build_mrt.py 產生、火車站資料 assets/rail.json
     由 tools/build_rail.py 產生，第一次打開場館資訊時才讀。
     附近有捷運站的館畫在捷運圖上，其他的館（桃園、臺中、臺南等）標在左側的「火車沿線」；
     全部的館都不在捷運站附近、又都在同一帶時（例如臺中市區、只選桃園市），改畫以火車站為底的圖 */
  let maps = null;      // { mrt, rail }，讀不到的那一份是 null
  let mapNote = false;  // 「地圖說明」是否展開（重畫地圖後維持原樣，不記住）
  function ensureMaps() {
    if (maps) return;
    maps = { loading: true };
    const get = (url, part) => lazy(url).then(doc => (doc && doc.stations && doc[part] ? doc : null), () => null);
    Promise.all([get('assets/mrt.json', 'lines'), get('assets/rail.json', 'line')]).then(([mrt, rail]) => {
      maps = { mrt, rail };
      if (S.sub === 'venues' && document.documentElement.classList.contains('ready')) renderVenues();
    });
  }
  /* 場館種類：決定地圖標記與卡片編號的顏色（展覽分頁的展館為 x） */
  const vcat = v => (v.tab ? 'x' : v.type === 'paid' ? 'paid' : v.type === 'library' ? 'lib' : v.kindLabel ? 'other' : 'pub');
  const hasPos = v => Number.isFinite(v.lat) && Number.isFinite(v.lng);
  /* 地圖上的簡短館名：去掉括號裡的分店資訊、圖書館的「○○市立圖書館」、親子館名稱前的區名與純英文的部分 */
  function shortName(v) {
    if (v.short) return v.short;  // 展館的通稱（北美館、松菸等）
    let s = v.name.replace(/（[^）]*）|\([^)]*\)|「[^」]*」/g, '').trim();
    const lib = s.match(/^(新北|臺北)市立圖書館(.+)$/);
    if (lib) return lib[2] === '總館' ? `${lib[1] === '新北' ? '新北' : '北'}市圖總館` : lib[2];
    s = s.replace(/^(板橋|土城|新莊|永和|中和|三重|五股|蘆洲|新店|樹林|泰山)(?=..+親子館$)/, '').replace(/^國家/, '');
    return s.split(/\s+/).filter(p => !/^[A-Za-z0-9&'.-]+$/.test(p)).join(' ') || s;
  }
  let measureCtx = null;
  function textWidth(text, font) {
    measureCtx = measureCtx || document.createElement('canvas').getContext('2d');
    measureCtx.font = font;
    return measureCtx.measureText(text).width;
  }
  /* 畫面看得到的高度：手機瀏覽器的網址列會收合，高度跟著變；同樣寬度時用出現過最小的高度，重畫地圖時大小才不會變來變去 */
  let seenView = { w: 0, h: 0 };
  function viewHeight() {
    const w = window.innerWidth, h = window.innerHeight;
    seenView = { w, h: seenView.w === w ? Math.min(seenView.h, h) : h };
    return seenView.h;
  }
  const r1 = x => Math.round(x * 10) / 10;
  /* 兩點（經度, 緯度）的遠近，以緯度 1 度為單位（約 111 公里）；只用來找最近的車站與排版，不顯示出來 */
  const apart = (a, b) => Math.hypot((a[0] - b[0]) * Math.cos(a[1] * Math.PI / 180), a[1] - b[1]);
  function nearest(v, stations, names = Object.keys(stations)) {
    let best = null;
    for (const name of names) {
      const d = apart([v.lng, v.lat], stations[name]);
      if (!best || d < best.d) best = { name, xy: stations[name], d };
    }
    return best;
  }
  /* 一個編號（可以點、可以用鍵盤操作）；hit 為加大的點選範圍 */
  const markSvg = (m, R, hit = '') => `<g class="mk c-${vcat(m.v)}${m.st ? ` s-${m.st.s}` : ''}" data-vid="${esc(m.v.id)}" tabindex="0" role="button" ` +
    `aria-label="${esc(`${m.no} ${m.v.name}${m.st ? `，${openText(m.st)}` : ''}：看這館的資料`)}">${hit}` +
    `<circle cx="${r1(m.x)}" cy="${r1(m.y)}" r="${R}"/><text x="${r1(m.x)}" y="${r1(m.y + R * 0.38)}">${m.no}</text></g>`;
  const railPath = d => `<path class="ra" d="${d}"/><path class="rb" d="${d}"/>`;  // 鐵路：灰底加白色虛線
  const railStop = (x, y) => `<rect x="${r1(x - 3.5)}" y="${r1(y - 3.5)}" width="7" height="7" rx="1"/>`;

  /* 火車沿線（示意）：離捷運站較遠的館標在最近的主要車站旁，車站由北到南排列，間距只大致反映遠近。
     HUBS 依沿線的順序；數字是沒有館的車站加入的順位（高度夠時由大到小加入，看得出大概在哪裡），0 表示有館才列 */
  const HUBS = { 基隆: 0, 汐止: 0, 臺北: 9, 板橋: 5, 樹林: 0, 鶯歌: 0, 桃園: 4, 高鐵桃園: 0, 中壢: 0, 新竹: 6, 苗栗: 0, 臺中: 7, 彰化: 0, 嘉義: 3, 臺南: 8 };
  const hubs = rail => Object.keys(HUBS).filter(n => rail.stations[n]);
  const STRIP = { R: 13, row: 28, line: 17, top: 25, bottom: 6, pad: 6 };
  function planStrip(pts, rail, narrow, font) {
    const names = hubs(rail);
    const at = Object.fromEntries(names.map(n => [n, []]));
    for (const p of pts) at[nearest(p.v, rail.stations, names).name].push(p);
    const need = names.filter(n => at[n].length || n === '臺北');
    const span = names.slice(names.indexOf(need[0]), names.indexOf(need[need.length - 1]) + 1);
    const size = narrow ? 12 : 13;
    // 較寬的畫面寫完整的館名；手機用簡稱，超過 4 個字時分成兩行（朱銘／美術館）
    const label = v => { const s = narrow ? shortName(v) : v.name; return narrow && s.length > 4 ? [s.slice(0, -3), s.slice(-3)] : [s]; };
    const wide = Math.max(...pts.flatMap(p => label(p.v)).map(t => textWidth(t, `700 ${size}px ${font}`)));
    const stop = Math.ceil(textWidth('臺北', `400 ${size - 1}px ${font}`));
    const x = STRIP.pad + stop + 9;  // 鐵路的位置：左邊是站名，右邊是編號與館名
    const high = n => Math.max(at[n].length * STRIP.row, STRIP.line);
    return { rail, at, need, span, size, label, x, high, w: Math.ceil(x + 9 + STRIP.R * 2 + 4 + wide + STRIP.pad),
      min: STRIP.top + need.reduce((h, n) => h + high(n), 0) + STRIP.bottom };
  }
  function stripSvg(plan, W, H) {
    const { rail, at, size, label, x, high } = plan, { R, row, line, top, pad } = STRIP;
    let spare = H - plan.min;
    const show = new Set(plan.need);
    for (const n of plan.span.filter(k => !show.has(k) && HUBS[k]).sort((a, b) => HUBS[b] - HUBS[a])) if (spare >= line + 2) { show.add(n); spare -= line; }
    const stops = plan.span.filter(n => show.has(n));
    const gaps = stops.slice(1).map((n, i) => Math.sqrt(apart(rail.stations[stops[i]], rail.stations[n])));
    const sum = gaps.reduce((a, b) => a + b, 0) || 1;
    const mx = x + 9 + R, tx = mx + R + 4;
    let y = top, names = '', dots = '', ties = '', labels = '', marks = '', y0 = 0, y1 = 0;
    stops.forEach((n, i) => {
      if (i) y += spare * gaps[i - 1] / sum;
      const c = y + high(n) / 2, ps = at[n];
      y += high(n);
      if (!i) y0 = c;
      y1 = c;
      dots += railStop(x, c);
      const parts = n.length > 3 ? [n.slice(0, -2), n.slice(-2)] : [n];
      names += parts.map((t, k) => `<text x="${r1(x - 7)}" y="${r1(c + size * 0.33 + (k - (parts.length - 1) / 2) * size)}">${esc(t)}</text>`).join('');
      const ys = ps.map((_, k) => c + (k - (ps.length - 1) / 2) * row);
      if (ys.length > 1) ties += `M${r1(x + 6)} ${r1(ys[0])}V${r1(ys[ys.length - 1])}`;
      ps.forEach((p, k) => {
        const m = { ...p, x: mx, y: ys[k] }, ls = label(p.v);
        ties += `M${r1(ys.length > 1 ? x + 6 : x + 4)} ${r1(m.y)}H${r1(mx - R)}`;
        labels += ls.map((t, j) => `<text x="${r1(tx)}" y="${r1(m.y + size * 0.36 + (j - (ls.length - 1) / 2) * size * 1.1)}"${m.st ? ` class="s-${m.st.s}"` : ''}>${esc(t)}</text>`).join('');
        marks += markSvg(m, R, `<rect class="hit" x="${r1(x + 6)}" y="${r1(m.y - row / 2)}" width="${r1(W - x - 6)}" height="${row}"/>`);
      });
    });
    return `<g class="rs" role="group" aria-label="火車沿線示意圖，由北到南"><rect class="rg" width="${W}" height="${H}"/>` +
      `<g aria-hidden="true"><text class="rt" x="${pad}" y="16">火車沿線</text><path class="tie" d="${ties}"/><g class="ln">${railPath(`M${x} ${r1(y0)}V${r1(y1)}`)}</g>` +
      `<g class="st">${dots}</g><g class="sn">${names}</g><g class="vl">${labels}</g></g><g class="vm">${marks}</g></g>`;
  }

  /* 依實際位置畫的圖：net 為底圖的車站與路線（捷運或火車），frame 為要畫進去的範圍 */
  function geoSvg(pts, net, f, W, H, narrow, font) {
    const PX = W < 300 ? 34 : narrow ? 44 : 72, PY = 30;
    const k = Math.min((W - 2 * PX) / f.sx, (H - 2 * PY) / f.sy);
    const X = lng => W / 2 + (lng - f.cx) * f.kx * k;
    const Y = lat => H / 2 - (lat - f.cy) * k;
    const inView = (x, y, m = 0) => x >= -m && x <= W + m && y >= -m && y <= H + m;
    // 範圍內的車站（轉乘站畫大一點）與經過的路線
    const lineCount = {};
    for (const l of net.lines) for (const name of new Set(l.paths.flat())) lineCount[name] = (lineCount[name] || 0) + 1;
    const stations = Object.entries(net.stations).map(([name, [lng, lat]]) => ({ name, x: X(lng), y: Y(lat), big: (lineCount[name] || 0) > 1 }))
      .filter(st => inView(st.x, st.y, 8));
    const paths = net.lines.map(l => l.paths.map(p => {
      const xy = p.map(name => net.stations[name]).filter(Boolean).map(([lng, lat]) => `${r1(X(lng))} ${r1(Y(lat))}`);
      const d = `M${xy.join('L')}`;
      return xy.length < 2 ? '' : net.rail ? railPath(d) : `<path d="${d}" stroke="${esc(l.color)}"/>`;
    }).join('')).join('');
    // 場館標記：編號圓點直徑 26–28 px（手指點得到）；和其他圓點重疊時，在原位置周圍由近而遠找不重疊的位置
    const R = narrow ? 13 : 14;
    const marks = [];
    const free = (x, y) => x >= R + 2 && x <= W - R - 2 && y >= R + 2 && y <= H - R - 2 && !marks.some(m => Math.hypot(m.x - x, m.y - y) < R * 2 + 2);
    for (const p of pts) {
      const x0 = X(p.v.lng), y0 = Y(p.v.lat);
      let x = x0, y = y0;
      for (let t = 1; t <= 48 && !free(x, y); t++) {
        const a = t * 2.4, d = R * (0.8 + t * 0.22);
        x = x0 + Math.cos(a) * d; y = y0 + Math.sin(a) * d;
      }
      marks.push({ ...p, x, y });
    }
    // 文字標籤：依序試右、左、下、上與四個斜角，和其他標記、標籤重疊或超出邊界就換位置，都放不下就不標。
    // 館不多時（6 館以內）館名再試左右錯開的位置，還是放不下就選蓋到最少車站圓點的位置，盡量每館都有名字
    const boxes = marks.map(m => ({ x0: m.x - R, y0: m.y - R, x1: m.x + R, y1: m.y + R }));
    const dotBoxes = stations.map(st => ({ x0: st.x - 4, y0: st.y - 4, x1: st.x + 4, y1: st.y + 4, big: st.big }));
    const cross = (b, q) => b.x0 < q.x1 && b.x1 > q.x0 && b.y0 < q.y1 && b.y1 > q.y0;
    const cost = b => (b.x0 < 2 || b.y0 < 2 || b.x1 > W - 2 || b.y1 > H - 2 || boxes.some(q => cross(b, q)) ? Infinity
      : dotBoxes.reduce((c, q) => c + (cross(b, q) ? (q.big ? 3 : 1) : 0), 0));
    const place = (text, x, y, r, size, weight, cls = '', must = false) => {
      const tw = textWidth(text, `${weight} ${size}px ${font}`), th = size * 1.25;
      const cands = [[r + 4, -th / 2], [-r - 4 - tw, -th / 2], [-tw / 2, r + 2], [-tw / 2, -r - 2 - th],
        [r + 2, -th - r * 0.4], [r + 2, r * 0.4], [-r - 2 - tw, -th - r * 0.4], [-r - 2 - tw, r * 0.4]];
      if (must) for (let t = 0.1; t < 0.45; t += 0.06) for (const g of [t, -t]) cands.push([(g - 0.5) * tw, r + 2], [(g - 0.5) * tw, -r - 2 - th]);
      let best = null;
      for (const [dx, dy] of cands) {
        const b = { x0: x + dx, y0: y + dy, x1: x + dx + tw, y1: y + dy + th }, c = cost(b);
        if (c < (best ? best.c : must ? Infinity : 1)) best = { b, c };
        if (!c) break;
      }
      if (!best) return '';
      boxes.push(best.b);
      return `<text x="${r1(best.b.x0)}" y="${r1(best.b.y0 + size * 0.92)}"${cls ? ` class="${cls}"` : ''}>${esc(text)}</text>`;
    };
    const vlabels = marks.map(m => place(shortName(m.v), m.x, m.y, R, narrow ? 12 : 13, 700, m.st ? `s-${m.st.s}` : '', marks.length <= 6)).join('');
    const slabels = stations.filter(st => inView(st.x, st.y)).map(st => place(st.name, st.x, st.y, 4, narrow ? 11 : 12, 400)).join('');
    const dots = stations.map(st => (net.rail ? railStop(st.x, st.y)
      : `<circle cx="${r1(st.x)}" cy="${r1(st.y)}" r="${st.big ? 4.5 : 3.5}"${st.big ? ' class="x"' : ''}/>`)).join('');
    return `<g class="ln" aria-hidden="true">${paths}</g><g class="st" aria-hidden="true">${dots}</g>` +
      `<g class="stl" aria-hidden="true">${slabels}</g><g class="vl" aria-hidden="true">${vlabels}</g><g class="vm">${marks.map(m => markSvg(m, R)).join('')}</g>`;
  }

  /* 畫地圖；沒有畫（全部地點、沒有位置資料、車站資料還沒讀到）時回傳 false。
     o.skip：不畫；o.label：地圖的名稱；o.cats：圖例的場館種類（省略時依場館類型） */
  function renderVenueMap(list, o) {
    const box = $('#vmap');
    const day = openDay;  // 在「哪天開放」選了日期時，編號標上開放狀態（s-open、s-closed、s-unknown）
    const numbered = list.map((v, i) => ({ v, no: i + 1, st: day ? openState(v, day) : null }));
    const cand = o.skip ? [] : numbered.filter(p => hasPos(p.v));
    if (cand.length && !maps) ensureMaps();
    const { mrt, rail } = maps && !maps.loading ? maps : {};
    // 約 3 公里內有捷運站的館畫在捷運圖上，其他的標在火車沿線；都不在捷運站附近、又都在同一帶（約 40 公里內）時，以火車站為底圖
    const near = mrt ? cand.filter(p => nearest(p.v, mrt.stations).d < 0.027) : [];
    const far = rail ? cand.filter(p => !near.includes(p)) : [];
    const local = !near.length && far.length > 0 && far.every(p => far.every(q => apart([p.v.lng, p.v.lat], [q.v.lng, q.v.lat]) < 0.36));
    const geo = near.length ? near : local ? far : [];
    const side = local ? [] : far;
    if (!geo.length && !side.length) { box.innerHTML = ''; return false; }
    // 量這一欄實際的寬度：容器空著時是隱藏的（#vmap:empty），先放個空元素讓它顯示；手機版外層是 display: contents，不能量外層
    box.innerHTML = '<i></i>';
    const W = Math.max(280, Math.round(box.clientWidth || 340));
    const narrow = W < 560;
    const font = getComputedStyle(box).fontFamily;
    const plan = side.length ? planStrip(side, rail, narrow, font) : null;
    const SW = !plan ? 0 : geo.length ? plan.w : W;
    // 範圍：畫出的場館，加上每館最近的捷運站（2 公里內），看得出各館靠近哪一站；
    // 以火車站為底圖時，加上最近的車站、臺鐵沿線最近的一站與最近的主要車站（12 公里內）。至少約 1.3 公里見方
    const net = near.length ? { stations: mrt.stations, lines: mrt.lines } : rail && { rail: true, stations: rail.stations, lines: [{ paths: [rail.line] }] };
    const stopsOf = v => (near.length ? [nearest(v, mrt.stations)] : [undefined, rail.line, hubs(rail)].map(names => nearest(v, rail.stations, names)));
    const frame = geo.flatMap(({ v }) => [[v.lng, v.lat]].concat(stopsOf(v).filter(s => s.d < (near.length ? 0.018 : 0.11)).map(s => s.xy)));
    const lngs = frame.map(p => p[0]), lats = frame.map(p => p[1]);
    const [w, e, s, n] = [Math.min(...lngs), Math.max(...lngs), Math.min(...lats), Math.max(...lats)];
    const kx = Math.cos(((s + n) / 2) * Math.PI / 180);
    const f = { kx, cx: (w + e) / 2, cy: (s + n) / 2, sx: Math.max((e - w) * kx, 0.012), sy: Math.max(n - s, 0.012) };
    // 高度依範圍的長寬比決定，但不超過畫面高度的 55%：捲到切換列下方時，按鈕和整張地圖同時看得到；
    // 手機再縮到打開頁面、還沒往下捲時就看得到整張地圖（選了日期後多出的時段那一列不計，地圖才不會跟著變大變小）；火車沿線的編號都要放得下
    const vh = viewHeight();
    const extra = [$('#ob-half'), $('#fac-sum')].reduce((h, el) => h + (el.offsetHeight ? el.offsetHeight + 8 : 0), 0);
    const room = phone.matches ? vh - (box.getBoundingClientRect().top + window.scrollY - extra) - 12 : Infinity;
    const H = Math.max(Math.min(Math.round(W * (plan ? 0.95 : Math.min(Math.max(f.sy / f.sx, 0.62), 1.1))), narrow ? 440 : 480, Math.round(vh * 0.55), Math.round(room)), narrow ? 280 : 260, plan ? plan.min : 0);
    // 路線、車站與文字標籤只是幫視覺定位（各館的資料都在下方卡片），螢幕閱讀器只讀編號按鈕；
    // 圖裡有可操作的編號，所以外層用 group 而不是 img（img 會把裡面的按鈕當成裝飾）
    const map = geo.length ? geoSvg(geo, net, f, W - SW, H, narrow, font) : '';
    const svg = `<svg viewBox="0 0 ${W} ${H}" role="group" aria-label="${esc(o.label)}">${plan ? stripSvg(plan, SW, H) : ''}` +
      `${plan && map ? `<svg x="${SW}" width="${W - SW}" height="${H}" viewBox="0 0 ${W - SW} ${H}">${map}</svg>` : map}</svg>`;
    // 圖例與說明
    const pts = [...geo, ...side];
    const other = [...new Set(pts.filter(p => vcat(p.v) === 'other').map(p => p.v.kindLabel))].join('、');
    const cats = (o.cats || [['pub', '公共親子館'], ['other', other], ['lib', '圖書館'], ['paid', '自費場館']]).filter(([c]) => pts.some(p => vcat(p.v) === c));
    const states = day ? `<span><i class="s-closed"></i>休館</span><span><i class="s-unknown"></i>請查官網</span>` : '';
    const stops = `${near.length ? '<span><i class="stn"></i>捷運站</span>' : ''}${far.length ? '<span><i class="stn rw"></i>火車站</span>' : ''}`;
    const off = numbered.filter(p => !pts.includes(p));
    const why = off.some(p => hasPos(p.v)) ? '離捷運站較遠' : `本站沒有這${off.length > 1 ? '些' : ''}館的位置資料`;
    box.innerHTML = `<figure class="vmap${narrow ? '' : ' wd'}${day ? ' op' : ''}">${svg}<figcaption>` +
      `<p class="vlegend">${cats.map(([c, t]) => `<span><i class="c-${c}"></i>${esc(t)}</span>`).join('')}${stops}${states}</p>` +
      `${day ? `<p class="lg">${esc(`${dayWord(day) === '今天' || dayWord(day) === '明天' ? `${dayWord(day)} ` : ''}${md(day)}（${wd(day)}）${HALF_NAMES[openHalf] || ''}：有顏色的編號為開放，灰色為休館，虛線為無法判斷、請查官網。`)}</p>` : ''}` +
      `<p>點編號可看該館的資料。${side.length ? `${geo.length ? '不在捷運圖上的館，標在左側' : '各館標在'}最近的火車站旁（由北到南，不按實際距離）。` : ''}` +
      `${off.length ? `沒有標在地圖上（${esc(why)}）：${off.map(p => `${p.no} ${esc(shortName(p.v))}`).join('、')}。` : ''}</p>` +
      `<details class="mnote"${mapNote ? ' open' : ''}><summary>地圖說明</summary><p>${pts.some(p => p.v.approx) ? '部分場館的位置為估計值，' : ''}實際位置以卡片上的地址為準。` +
      `${side.length ? '火車沿線只表示各館大約在哪個車站一帶，到館可能還要轉乘；高鐵桃園站不在臺鐵路線上。' : ''}</p>` +
      `<p>${near.length ? `捷運車站：臺北捷運公司開放資料（${esc(mrt.updated || '')}），目前只有臺北捷運與環狀線。` : ''}` +
      `${far.length ? `火車站：臺鐵公司開放資料（${esc(rail.fetched || '')} 下載）。` : ''}</p></details></figcaption></figure>`;
    return true;
  }
  /* 點地圖上的編號：捲到該館的卡片（手機上同時展開更多資料）並閃一下；卡片收合在「顯示全部」裡時先展開 */
  function focusVenue(id) {
    let el = document.getElementById(`vc-${id}`);
    if (!el) { venuesAll = venueKey(); renderVenues(); el = document.getElementById(`vc-${id}`); }
    if (!el) return;
    const more = el.querySelector('.vmore');
    if (more) more.open = true;  // 手機：展開「更多資料」
    $('#venues').classList.add('full');  // 排出每張卡片真正的高度；還沒捲到的卡片只有估計高度，會捲到別館的卡片
    el.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth', block: more ? 'start' : 'center' });
    el.classList.remove('flash');
    void el.offsetWidth;  // 重新播放提示動畫
    el.classList.add('flash');
    setTimeout(() => el.classList.remove('flash'), 1900);
  }

  /* ---------- 嬰幼兒設施 ----------
     各館的哺乳室、尿布台、寶寶區（0–2 歲區、爬行區等）、推車、電梯與停車，由人工查核官方資料（config/facilities.json），
     只列出官方寫明的項目；商場或同棟大樓的哺乳室在標籤註明。官方沒寫的不代表沒有，卡片上註明「官方資料沒寫」 */
  const FAC = { nursing: '哺乳室', diaper: '尿布台', baby: '寶寶區', stroller: '推車', elevator: '電梯', parking: '停車', other: '其他' };
  const FAC_FILTER = ['nursing', 'diaper', 'baby', 'stroller', 'elevator', 'parking'];  // 場館資訊可以篩選的設施
  let facSel = [];  // 場館資訊「只看有這些設施的館」（不記住）
  const facItems = v => (v.fac && v.fac.items) || [];
  const facHas = (v, k) => facItems(v).some(it => it.k === k);
  /* 卡片上的設施標籤（每種一個，「其他」只寫在說明裡），例如「哺乳室（商場）」「0–2 歲區」 */
  function facNames(v) {
    const seen = new Set();
    return facItems(v).filter(it => it.k !== 'other' && !seen.has(it.k) && seen.add(it.k)).map(it => it.c || FAC[it.k]);
  }
  /* 官方沒寫時特別註明的設施：哺乳室、尿布台；親子館與自費場館另加寶寶區 */
  const facKeys = v => (v.type === 'public' || v.type === 'paid' ? ['nursing', 'diaper', 'baby'] : ['nursing', 'diaper']);
  const srcLinks = list => list.map(src => {
    const u = safeUrl(src.url);
    return u ? `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(src.label)}</a>` : esc(src.label);
  }).join('、');
  function facParts(v) {
    const items = facItems(v);
    if (!items.length) return null;
    const names = facNames(v);
    const miss = facKeys(v).filter(k => !facHas(v, k)).map(k => FAC[k]);
    return {
      tags: `<p class="fh"><b>嬰幼兒設施</b>${names.length ? names.map(n => `<span class="fx">${esc(n)}</span>`).join('') : '<span>見說明</span>'}</p>`,
      notes: `<dl>${items.map(it => `<dt>${esc(FAC[it.k] || '')}</dt><dd>${esc(it.t)}</dd>`).join('')}</dl>` +
        `${miss.length ? `<p class="hint">本站查到的官方資料沒寫：${esc(miss.join('、'))}（不代表沒有，請洽館方）。</p>` : ''}` +
        `<p class="hint">來源：${srcLinks(v.fac.sources || [])}；查核日期 ${esc(v.fac.checked || '')}。</p>`,
    };
  }
  const FAC_NONE = '<div class="fac none"><p class="fh"><b>嬰幼兒設施</b><span>本站尚未查到官方資料，請洽館方。</span></p></div>';
  /* 自費場館的「1 大 1 嬰」：官方有寫嬰幼兒票價的館依孩子月齡分列，有填孩子生日時標出適用的那一項；課程類不列 */
  function babyPrice(v) {
    if (v.type !== 'paid' || /課程/.test(v.kindLabel || '')) return '';
    const p = v.fac && v.fac.price;
    if (!p) return '<span class="bp-none">尚未查到官方的嬰幼兒票價，請洽館方（上方費用為一般票價或參考價）。</span>';
    const age = S.birth ? ageMonths(S.birth, NOW.date) : null;
    const rules = p.rules.map(r => {
      const hit = age != null && age >= (r.minMonths || 0) && (r.maxMonths == null || age < r.maxMonths);
      return `<li${hit ? ' class="hit"' : ''}><b>NT$${num(r.price)}</b> ${esc(r.t)}${hit ? `<em>孩子目前 ${esc(ageLabel(age))}，適用這一項</em>` : ''}</li>`;
    }).join('');
    const src = srcLinks((p.src || []).map(i => (v.fac.sources || [])[i]).filter(Boolean));
    return `<ul class="bp">${rules}</ul>${p.more ? `<p class="bp-more">${esc(p.more)}</p>` : ''}` +
      `<p class="bp-more">票價來源：${src || '館方官網'}；查核日期 ${esc(v.fac.checked || '')}，以現場公告為準。</p>`;
  }
  /* 場館資訊的「嬰幼兒設施」篩選：按了只列出有這些設施的館（可複選，要全部都有），按鈕上的數字是有這項設施的館數 */
  function renderFacBar(all, list) {
    const row = $('#ob-fac'), sum = $('#fac-sum');
    const count = k => all.filter(v => facHas(v, k)).length;
    const kinds = FAC_FILTER.filter(k => count(k) || facSel.includes(k));
    row.hidden = !kinds.length;
    const focused = document.activeElement && document.activeElement.closest('#ob-fac [data-fac]');
    row.innerHTML = !kinds.length ? '' : '<span class="ob-lab" aria-hidden="true">嬰幼兒<wbr>設施</span>' + kinds.map(k => {
      const on = facSel.includes(k);
      return `<button type="button" class="ob fb${on ? ' on' : ''}" data-fac="${k}" aria-pressed="${on}">${FAC[k]} <small>${num(count(k))}</small></button>`;
    }).join('');
    if (focused) { const b = $(`#ob-fac [data-fac="${focused.dataset.fac}"]`); if (b) b.focus(); }  // 重畫後焦點留在原來的按鈕
    const names = facSel.map(k => FAC[k]).join('、');
    sum.innerHTML = facSel.length ? `<span class="lg">有${names}的館：${num(list.length)} 館。只計官方資料寫明的設施，沒寫不代表沒有。</span>` +
      `<span class="sm">有${names}：${num(list.length)} 館（官方沒寫的不代表沒有）</span>` : '';
  }

  /* 場館卡片（活動與展覽分頁共用）。
     rows：[標題, 內容, 連結, 內容是否為組好的 HTML, 手機上是否直接列出]；links：[按鈕的 HTML, 手機上是否直接列出]。
     較寬的畫面全部列出；手機上一張卡片原本就佔滿整個畫面，只列名稱、開放狀態、活動數、設施標籤、地址、開放時間與主要按鈕，
     其餘（電話、費用、報名規則、休館日、設施說明與其他連結等）收在「更多資料」，從地圖點編號過來時自動展開 */
  function venueShell(v, no, { type, tagCls = '', near = '', counts, extra = '', rows, notes = [], links }) {
    const badge = no ? `<span class="vno c-${vcat(v)}" aria-label="地圖編號 ${no}">${no}</span>` : '';
    const h3 = `<h3>${badge}${esc(v.name)}</h3><span class="tag${tagCls}">${esc(type)}</span>`;
    const dl = list => (list.length ? `<dl>${list.map(([k, val, href, raw]) => `<dt>${esc(k)}</dt><dd>${raw ? val : k === '電話' ? telHTML(val) : linkCell(val, href)}</dd>`).join('')}</dl>` : '');
    const hints = notes.filter(Boolean).map(t => `<p class="hint">${esc(t)}</p>`).join('');
    const btns = list => list.map(l => l[0]).join('');
    const fac = facParts(v);
    const open = `<article class="vc" id="vc-${esc(v.id)}">`;
    if (!phone.matches) {
      return `${open}<header>${h3}</header>${openLine(v)}${near}<p class="vn">${counts}${extra}</p>` +
        `${fac ? `<div class="fac">${fac.tags}<details class="fdx"><summary>設施說明與來源</summary>${fac.notes}</details></div>` : FAC_NONE}` +
        `${dl(rows)}${hints}<p class="vb">${btns(links)}</p></article>`;
    }
    const main = links.filter(l => l[1]), rest = links.filter(l => !l[1]);
    return `${open}<header>${h3}<p class="vn">${counts}</p></header>${openLine(v)}${near}${extra ? `<p class="vn">${extra}</p>` : ''}` +
      `${fac ? `<div class="fac">${fac.tags}</div>` : ''}${dl(rows.filter(r => r[4]))}` +
      `<div class="act"><details class="vmore"><summary>${seg('更多', '資料')}</summary>${dl(rows.filter(r => !r[4]))}` +
      `${fac ? `<div class="fac"><p class="fh"><b>設施說明</b></p>${fac.notes}</div>` : FAC_NONE}${hints}` +
      `${rest.length ? `<p class="vb">${btns(rest)}</p>` : ''}</details>${main.length ? `<p class="vb">${btns(main)}</p>` : ''}</div></article>`;
  }

  /* no：場館在地圖上的編號（有畫地圖時才有，0 表示不編號） */
  function venueCard(v, no = 0) {
    // 「全部地點」時註明屬於哪些地點分頁；不顯示距離
    const tabs = S.loc === 'all' ? v.near.map(locName).filter(Boolean).join('、') : '';
    const evs = D.events.filter(x => x.venueId === v.id && x.date >= NOW.date && x.date <= END && x.k !== 'space' && !isPast(x));
    const open = evs.filter(x => x.g === 'avail').length;
    // 入館時段另外存放，先用場館資料裡各日的可預約時段數
    const week = addDays(NOW.date, 6);
    let slots = 0;
    for (const [d, k] of Object.entries(v.openSlots)) if (d >= NOW.date && d <= week) slots += k;
    const closures = v.closures.filter(c => c.date >= NOW.date).slice(0, 3).map(c => `${md(c.date)} ${closureText(c.text)}`).join('、');
    const rows = [['地址', v.address, v.address ? venueMap(v) : '', false, true], ['電話', v.phone], ['開放', v.hours, '', false, true],
      ['費用', v.fee, '', false, v.type === 'paid'], ['1大1嬰', babyPrice(v), '', true],
      ['報名', v.regRule], ['休館', closures], ['營運', v.operator], ['特色', v.notes]].filter(r => r[1]);
    const lib = v.type === 'library';
    // 自費場館分頁裡的卡片標示種類（自費親子館、室內遊戲場、親子課程）
    const type = v.type === 'paid' ? (v.kindLabel || '自費場館') : `${v.city || ''}${lib ? '公共圖書館' : v.kindLabel || '公共親子館'}`;
    const links = [];
    const book = safeUrl(v.booking);
    // 報名網址也列在連結裡時（例如圖書館的活動報名網），只放一顆按鈕並沿用連結的名稱
    const same = v.links.find(l => safeUrl(l.url) === book);
    const bookLabel = same ? same.label : v.type === 'paid' ? '官網／購票' : v.noEvents ? (v.bookingLabel || '最新活動（官網）') : '報名／預約';
    // 沒有活動資料的館：有「最新活動」連結（例如臉書粉專）時提示點那顆，否則點主要按鈕
    const latest = v.links.find(l => /最新活動/.test(l.label) && safeUrl(l.url) && safeUrl(l.url) !== book);
    const blank = v.noEvents && !evs.length;
    if (book) links.push([`<a class="btn pri" href="${esc(book)}" target="_blank" rel="noopener">${esc(bookLabel)}</a>`, !(blank && latest)]);
    // 同一個月有兩張以上的行事曆（例如分成兩頁）時加上編號，按鈕才不會看起來重複
    const perMonth = {};
    for (const c of v.calendars) perMonth[c.month] = (perMonth[c.month] || 0) + 1;
    const seen = {};
    for (const c of v.calendars) {
      const u = safeUrl(c.url);
      seen[c.month] = (seen[c.month] || 0) + 1;
      const no = perMonth[c.month] > 1 ? `（${seen[c.month]}）` : '';
      if (u) links.push([`<a class="btn" href="${esc(u)}" target="_blank" rel="noopener">${esc(Number(c.month.slice(5)))}月行事曆${no}</a>`]);
    }
    for (const l of v.links) {
      const u = safeUrl(l.url);
      if (u && u !== book) links.push([`<a class="btn" href="${esc(u)}" target="_blank" rel="noopener">${esc(l.label)}</a>`, blank && l === latest]);
    }
    if (evs.length) links.push([`<button type="button" class="btn" data-venue="${esc(v.id)}">只看這館活動</button>`, true]);
    const counts = blank
      ? `<span>本站沒有這館的活動資料，請點「${esc(latest ? latest.label : bookLabel)}」查看</span>`
      : v.type === 'paid' && !evs.length
      ? '<span>現場或線上購票，無固定場次</span>'
      : `<span><b>${num(evs.length)}</b> 場活動</span><span><b>${num(open)}</b> 場${lib ? '可報名／參加' : '可報名'}</span>`;
    // 點了列出這館的免費自由玩時段（回到活動排程、只看這館，並勾選「新北親子館免費自由玩時段」）
    const extra = !blank && slots
      ? `<button type="button" class="vlink" data-venue="${esc(v.id)}" data-space="1"><b>${num(slots)}</b> 個免費自由玩時段可預約（7 天內）</button>` : '';
    return venueShell(v, no, {
      type, tagCls: v.type === 'paid' ? ' paid' : lib ? ' lib' : '', near: tabs ? `<p class="vd">鄰近 ${esc(tabs)}</p>` : '',
      counts, extra, rows, links, notes: [v.checked ? `票價與時間為參考資訊，查核日期 ${v.checked}。` : '', v.hint],
    });
  }

  /* 場館展開狀態的鍵：分頁加上地點（展覽分頁為縣市） */
  const venueKey = () => `${S.view}|${isAct(S.view) ? S.loc : S.xcity}`;
  /* 展覽分頁的場館資訊：本站直接讀取官網的展館（含分館），依縣市排列，同縣市依設定檔的順序；不依遠近 */
  function expoVenues() {
    const order = c => CITIES.indexOf(c);
    return D.expo.venues.filter(v => v.tab === S.view && (!S.xcity || v.city === S.xcity))
      .sort((a, b) => order(a.city) - order(b.city));
  }
  /* 展館卡片：展出中、即將開展的檔數與親子相關檔數，地址、開放時間、休館日與官網 */
  function expoVenueCard(v, no = 0) {
    const xs = D.expo.list.filter(x => x.vkey === v.id && x.tab === S.view && !(x.end && x.end < NOW.date));
    const soon = xs.filter(x => x.start && x.start > NOW.date).length;
    const kids = xs.filter(x => x.kid).length;
    const closures = v.closures.filter(c => c.date >= NOW.date).slice(0, 3).map(c => `${md(c.date)} ${closureText(c.text)}`).join('、');
    const kidText = v.allKid ? '展覽以兒童與親子為主要對象' : v.kidAreas.length ? `館方兒童展區：${v.kidAreas.join('、')}` : '';
    const rows = [['地址', v.address, v.address ? venueMap(v) : '', false, true], ['開放', v.hours, '', false, true], ['費用', v.fee], ['休館', closures], ['親子', kidText]].filter(r => r[1]);
    const links = [];
    const url = safeUrl(v.url);
    if (url) links.push([`<a class="btn pri" href="${esc(url)}" target="_blank" rel="noopener">官網</a>`, true]);
    if (xs.length) links.push([`<button type="button" class="btn" data-xvenue="${esc(v.id)}">只看這館展覽</button>`, true]);
    const counts = xs.length
      ? `<span><b>${num(xs.length - soon)}</b> 檔展出中</span>${soon ? `<span><b>${num(soon)}</b> 檔即將開展</span>` : ''}<span>親子相關 <b>${num(kids)}</b> 檔</span>`
      : '<span>本站目前沒有這館的展覽資料，請看官網</span>';
    const note = v.checked ? `開放時間查核日期 ${v.checked}，以官網公告為準。` : v.hours ? '' : '本站沒有這館的開放時間，請看官網。';
    return venueShell(v, no, { type: [v.city, v.kind || '展館'].filter(Boolean).join('・'), counts, rows, links, notes: [note] });
  }
  /* 活動分頁的周邊場館：依類型（公共親子館、育兒友善園等其他公共場館、圖書館、自費場館）與館名排列，
     不依遠近，以免透露各地點的位置 */
  function actVenueView() {
    const list = venuesInScope(true).slice();
    const order = v => VTYPE[v.type] ?? 0;
    const rank = v => order(v) * 2 + (v.kindLabel ? 1 : 0);
    list.sort((a, b) => rank(a) - rank(b) || (a.kindLabel || '').localeCompare(b.kindLabel || '', 'zh-Hant-TW')
      || a.name.localeCompare(b.name, 'zh-Hant-TW'));
    const n = t => list.filter(v => order(v) === VTYPE[t]).length;
    const libs = n('library');
    const where = S.loc === 'all' ? '全部地點周邊' : isArea(S.loc) ? `${locName(S.loc)}內` : `${locName(S.loc)}周邊`;
    // 育兒友善園、國家兒童未來館、玩具銀行也是公共場館；自費場館也可能分種類（kindLabel 標示種類），各自計數
    const kinds = {};
    for (const v of list) if (v.type !== 'library' && v.kindLabel) kinds[v.kindLabel] = (kinds[v.kindLabel] || 0) + 1;
    const other = Object.values(kinds).reduce((a, b) => a + b, 0);
    const kindText = Object.entries(kinds).map(([k, c]) => `、${k} ${c} 間`).join('');
    const sub = paidView()
      ? `${where}：自費場館 ${list.length} 間${other ? `（${Object.entries(kinds).map(([k, c]) => `${k} ${c} 間`).join('、')}）` : ''}。票價與營業時間為參考資訊，以各館官網為準。`
      : `${where}：公共親子館 ${n('public') - other} 間${kindText}${libs ? `、公共圖書館 ${libs} 間（近期有親子活動的分館）` : ''}`;
    // 選了單一地點時，註明這些場館位在哪些行政區
    const dists = S.loc === 'all' ? '' : locDistricts(S.loc);
    const subText = dists ? `${sub}${paidView() ? '' : '。'}場館位在${dists}。` : sub;
    const map = { skip: S.loc === 'all', label: `${where}場館位置示意圖` };
    return { list, head: '周邊場館', sub: subText, map, card: venueCard };
  }
  function expoVenueView() {
    if (D.expo.loading || D.expo.error) return { list: [], head: XTAB[S.view].venues, sub: D.expo.loading ? '讀取中…' : '展覽資料暫時無法載入。', map: { skip: true }, card: expoVenueCard };
    const list = expoVenues();
    const city = S.xcity || '五都';
    const sub = `${city}：${list.length} 館。這裡列出本站直接讀取官網展覽的館，文化部資料中的其他展覽場地不列出。`;
    const map = { label: `${city}${XTAB[S.view].venues}位置示意圖`, cats: [['x', XTAB[S.view].venues]] };
    return { list, head: XTAB[S.view].venues, sub, map, card: expoVenueCard };
  }

  function renderVenues() {
    const act = isAct(S.view);
    const { list: all, head, sub, map, card } = act ? actVenueView() : expoVenueView();
    // 嬰幼兒設施篩選：要有選取的全部設施（只計官方資料寫明的設施）
    const list = facSel.length ? all.filter(v => facSel.every(k => facHas(v, k))) : all;
    $('#ven-h').textContent = head;
    // 手機把這段說明放在地圖下方；選了日期時，推算的說明也寫在這裡（.sm 只在手機顯示，較寬的畫面寫在按鈕下方的摘要）
    $('#ven-sub').innerHTML = esc(sub) + (openDay && all.length ? `<span class="sm">${sub.endsWith('。') ? '' : '。'}開放情形依各館公告推算${openHalf ? '' : '，只判斷當天是否開館'}，臨時休館以官網為準。</span>` : '');
    renderOpenBar(list, all);
    renderFacBar(all, list);
    // 場館多時先顯示前幾館（手機 6 館、電腦 9 館），其餘按按鈕展開
    const limit = phone.matches ? 6 : 9;
    const fold = list.length > limit + 3;
    const showAll = !fold || venuesAll === venueKey();
    // 地圖只在「場館資訊」畫面畫；卡片的編號和地圖上的編號相同
    const mapped = S.sub === 'venues' && renderVenueMap(list, map);
    const empty = act || !(D.expo.loading || D.expo.error) ? '這個範圍內沒有場館。' : sub;
    const none = facSel.length && all.length
      ? `<p class="empty">沒有同時有${esc(facSel.map(k => FAC[k]).join('、'))}的館（只計官方資料寫明的設施）。<button type="button" class="btn small" data-fac-clear>清除設施條件</button></p>`
      : `<p class="empty">${esc(empty)}</p>`;
    $('#venues').innerHTML = (showAll ? list : list.slice(0, limit)).map((v, i) => card(v, mapped ? i + 1 : 0)).join('') || none;
    const btn = $('#ven-more');
    btn.hidden = !fold;
    btn.textContent = showAll ? '收合場館' : `顯示全部 ${num(list.length)} 館（還有 ${num(list.length - limit)} 館）`;
    btn.setAttribute('aria-expanded', String(showAll));
  }

  /* ---------- 展覽、美術館 ---------- */
  /* venue：是否套用「只看這館展覽」（分頁上的檔數不套用） */
  function expoMatches(x, tab, { venue = true } = {}) {
    if (x.tab !== tab) return false;
    if (x.end && x.end < NOW.date) return false; // 上次更新後才結束的展覽
    if (!S.xall && !x.kid) return false;
    if (S.xcity && x.city !== S.xcity) return false;
    if (venue && S.xvenue && x.vkey !== S.xvenue) return false;
    if (XQ.length && !XQ.every(t => termHit(x.hay, t))) return false;
    return true;
  }
  const expoCount = tab => D.expo.list.filter(x => expoMatches(x, tab, { venue: false })).length;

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

  /* 親子相關的依據改成白話：「展名提到「兒童」」→「兒童主題」、「兒童向主題「恐龍」」→「恐龍主題」、
     「介紹提到「親子」「兒童」」→「介紹寫到親子、兒童」、「兒童展區：探索基地」→「兒童展區（探索基地）」 */
  const KID_WORDS = { 親子: '親子', 大手牽小手: '親子', 闔家: '闔家觀賞', 全家大小: '闔家觀賞', 兒童: '兒童', 孩童: '兒童', 小朋友: '兒童',
    孩子: '兒童', 兒少: '兒童', 學童: '兒童', 小小: '兒童', 幼兒: '幼兒', 寶寶: '幼兒', 嬰幼: '幼兒' };
  function kidTag(why) {
    let m;
    if ((m = /^展名提到「(.+)」$/.exec(why))) return KID_WORDS[m[1]] === '闔家觀賞' ? '闔家觀賞' : `${KID_WORDS[m[1]] || m[1]}主題`;
    if ((m = /^兒童向主題「(.+)」$/.exec(why))) return `${m[1]}主題`;
    if ((m = /^介紹提到((?:「[^」]+」)+)$/.exec(why))) return `介紹寫到${m[1].slice(1, -1).split('」「').join('、')}`;
    if ((m = /^兒童展區：(.+)$/.exec(why))) return `兒童展區（${m[1]}）`;
    return why;
  }
  function expoCard(x) {
    const st = expoStatus(x);
    const map = x.venue || x.address ? MAPS + encodeURIComponent(plain(`${x.venue || ''} ${x.address || ''}`)) : '';
    const tags = [];
    if (x.kid && x.kidWhy) tags.push(`<span class="kid">${esc(kidTag(x.kidWhy))}</span>`);
    if (x.ageText) tags.push(`<span class="age">${esc(x.ageText)}</span>`);  // 介紹寫到的適合年齡、VR 的年齡限制提醒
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
      `<div class="act"><details><summary>${x.desc ? '展覽介紹' : '詳情'}</summary><dl>${rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join('')}</dl>` +
      `${x.desc ? `<p class="desc">${esc(x.desc)}</p>` : ''}</details>` +
      `${url ? `<p class="vb"><a class="btn go" href="${esc(url)}" target="_blank" rel="noopener">展覽頁面</a></p>` : ''}</div></article>`;
  }

  function renderExpo() {
    const tab = S.view;
    $('#x-h').textContent = XTAB[tab].name;
    // 手機省略縣市名稱（下面就是縣市按鈕）
    $('#x-lead').innerHTML = `<span class="lg">${CITIES.slice(1).join('、')}的</span><span>${esc(XTAB[tab].lead)}</span><span class="lg">${esc(XTAB[tab].more)}</span>。`;
    const xv = D.expo.venueById[S.xvenue];
    $('#x-active').innerHTML = xv ? `<button type="button" data-clear="xvenue">只看 ${esc(xv.name)} ✕</button>` : '';
    if (D.expo.loading) {
      $('#x-sum').textContent = '';
      $('#xlist').innerHTML = '<p class="empty loading">載入中…</p>';
      return;
    }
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
    const hints = [!S.xall && '勾選「也顯示一般展覽」', S.xvenue && '取消「只看這館」', S.xcity && '改選「全部」縣市', XQ.length && '清除關鍵字'].filter(Boolean);
    $('#xlist').innerHTML = `<p class="empty">目前沒有符合條件的${S.xall ? '' : '親子相關'}展覽。${hints.length ? `可以${hints.join('、')}。` : ''}</p>`;
  }

  function sourceItems(sources, unit) {
    return Object.values(sources).map(s => {
      const [cls, text] = s.ok ? ['ok', '更新正常'] : s.error === 'skipped' ? ['bad', '尚未更新']
        : s.withheld ? ['bad', '暫時無法更新，暫不列出'] : ['bad', '本次更新失敗，沿用上次資料'];
      return `<li><b>${esc(s.label)}</b><span class="${cls}">${text}</span>` +
        `<span>${num(s.count || 0)} ${unit}，最後成功更新 ${esc(fmtStamp(s.updatedAt))}</span></li>`;
    }).join('');
  }
  function renderSources() {
    // 收合時也看得出有沒有來源更新失敗
    const all = Object.values(D.sources).concat(D.expo.loading || D.expo.error ? [] : Object.values(D.expo.sources));
    const bad = all.filter(s => !s.ok).length;
    const sum = $('#src-sum');
    sum.textContent = bad ? `（${bad} 個來源本次未更新）` : all.length ? '（全部正常）' : '';
    sum.className = bad ? 'bad' : '';
    $('#sources').innerHTML = sourceItems(D.sources, '筆');
    $('#x-sources').innerHTML = D.expo.loading ? '<li><b>展覽資料</b><span>讀取中…</span></li>'
      : D.expo.error ? `<li><b>展覽資料</b><span class="bad">暫時無法載入</span><span>${esc(D.expo.error)}</span></li>`
      : sourceItems(D.expo.sources, '檔');
  }

  /* ---------- controls ---------- */
  function syncControls() {
    $('#f-range').value = S.range;
    $('#f-birth').value = S.birth;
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
  /* 重設篩選：期間、狀態、類型、關鍵字、只看免費、日期與場館恢復預設；保留地點、孩子生日、分頁與展覽的設定 */
  function resetFilters() {
    S = { ...DEFAULTS, groups: DEFAULTS.groups.slice(), kinds: DEFAULTS.kinds.slice(), kindsKnown: KINDS.slice(), loc: S.loc, birth: S.birth, view: S.view, sub: S.sub, xcity: S.xcity, xall: S.xall, xq: S.xq };
    autoSpace();
    syncControls();
    changed();
  }
  function bindControls() {
    $('#filters').addEventListener('submit', e => e.preventDefault());
    $('#f-range').addEventListener('change', e => { S.range = e.target.value; S.day = ''; changed(); });
    $('#f-birth').addEventListener('change', e => {
      const v = e.target.value;
      S.birth = /^\d{4}-\d{2}-\d{2}$/.test(v) && v <= NOW.date ? v : '';
      autoSpace();
      syncControls();
      changed();
    });
    let t = 0;
    $('#f-q').addEventListener('input', e => { clearTimeout(t); t = setTimeout(() => { S.q = e.target.value; changed(); }, 200); });
    $('#f-free').addEventListener('change', e => { S.free = e.target.checked; changed(); });
    for (const el of $$('input[name=g]')) el.addEventListener('change', () => { S.groups = $$('input[name=g]:checked').map(i => i.value); changed(); });
    for (const el of $$('input[name=k]')) el.addEventListener('change', () => {
      S.kinds = $$('input[name=k]:checked').map(i => i.value);
      if (el.value === 'space') S.spaceSet = true;  // 自己勾選或取消過之後，不再依孩子年齡自動切換
      changed();
    });
    $('#f-reset').addEventListener('click', resetFilters);
    $('#we').addEventListener('click', () => {
      S.day = S.day === 'we' ? '' : 'we';
      changed();
      if (S.day) scrollToResults();
    });
    $('#strip').addEventListener('click', e => {
      const b = e.target.closest('[data-day]');
      if (!b) return;
      S.day = S.day === b.dataset.day ? '' : b.dataset.day;
      changed();
      if (S.day) scrollToResults();
    });
    $('#active').addEventListener('click', e => {
      // 「填孩子生日」：打開篩選條件，游標移到生日欄（支援的瀏覽器直接打開日期選擇器）
      if (e.target.closest('[data-ask=birth]')) {
        $('#fbox').open = true;
        const f = $('#f-birth');
        f.focus();
        try { if (f.showPicker) f.showPicker(); } catch (err) { /* 不支援時只移動游標 */ }
        return;
      }
      const b = e.target.closest('[data-clear]');
      if (!b) return;
      const k = b.dataset.clear;
      if (k === 'all') resetFilters();
      else {
        if (k === 'birth') { S.birth = ''; autoSpace(); }
        else if (k === 'range') S.range = DEFAULTS.range;
        else if (k === 'groups') S.groups = DEFAULTS.groups.slice();
        else if (k === 'kinds') { S.kinds = DEFAULTS.kinds.slice(); S.spaceSet = false; autoSpace(); }
        else if (k === 'free') S.free = false;
        else if (k === 'fav') S.fav = false;
        else S[k] = '';  // day、venue、q
        syncControls();
        changed();
      }
      // 按下的條件按鈕已經消失：焦點移到下一個條件按鈕，沒有的話移到活動排程的標題
      ($('#active [data-clear]') || $('#results')).focus({ preventScroll: true });
    });
    $('#venues').addEventListener('click', e => {
      const b = e.target.closest('[data-venue]');
      if (!b) return;
      S.venue = b.dataset.venue;
      S.day = '';
      // 「N 個免費自由玩時段可預約」：一起列出入館時段
      if (b.dataset.space && !S.kinds.includes('space')) { S.kinds = S.kinds.concat('space'); S.spaceSet = true; syncControls(); }
      showList();
      changed();
      jumpTo($('#results'), true);
    });
    $('#more').addEventListener('click', appendList);
    $('#ven-more').addEventListener('click', e => {
      const key = `${S.view}|${S.loc}`;
      const closing = venuesAll === key;
      venuesAll = closing ? '' : key;
      renderVenues();
      if (closing) e.currentTarget.scrollIntoView({ block: 'center' });  // 收合後清單變短，把按鈕捲回畫面中
    });
    // 地圖上的場館編號：點一下（或用鍵盤 Enter／空白鍵）跳到該館的卡片
    $('#vmap').addEventListener('click', e => { const g = e.target.closest('[data-vid]'); if (g) focusVenue(g.dataset.vid); });
    $('#vmap').addEventListener('toggle', e => { if (e.target.classList.contains('mnote')) mapNote = e.target.open; }, true);
    $('#vmap').addEventListener('keydown', e => {
      const g = e.target.closest('[data-vid]');
      if (g && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); focusVenue(g.dataset.vid); }
    });
    // 「哪天開放」：日期再按一次取消；選了日期後可再選上午、下午
    $('#vopen').addEventListener('click', e => {
      // 「嬰幼兒設施」：再按一次取消，可複選
      const f = e.target.closest('[data-fac]');
      if (f) {
        const k = f.dataset.fac;
        facSel = facSel.includes(k) ? facSel.filter(x => x !== k) : FAC_FILTER.filter(x => x === k || facSel.includes(x));
        renderVenues();
        return;
      }
      const b = e.target.closest('[data-open], [data-half]');
      if (!b) return;
      if (b.dataset.half != null) openHalf = b.dataset.half;
      else {
        openDay = openDay === b.dataset.open ? '' : b.dataset.open;
        if (!openDay) openHalf = '';
      }
      renderVenues();
    });
    $('#vopen').addEventListener('change', e => {
      if (e.target.id !== 'ob-date') return;
      const v = e.target.value;
      // 用鍵盤輸入到一半（年份先是 0002 年）或超出範圍的日期：先不套用，也不清掉欄位，才能繼續輸入
      if (v && !(/^\d{4}-\d{2}-\d{2}$/.test(v) && v >= NOW.date && v <= addDays(NOW.date, OPEN_DAYS - 1))) return;
      openDay = v;
      if (!openDay) openHalf = '';
      renderVenues();
    });
    // 沒有符合嬰幼兒設施條件的館時的「清除設施條件」
    $('#venues').addEventListener('click', e => {
      if (!e.target.closest('[data-fac-clear]')) return;
      facSel = [];
      renderVenues();
      const b = $('#ob-fac [data-fac]');
      if (b) b.focus({ preventScroll: true });  // 按下的按鈕已經消失，焦點移到設施的第一個按鈕
    });
    // 展館卡片的「只看這館展覽」：回到展覽排程，只列出這館的展覽
    $('#venues').addEventListener('click', e => {
      const b = e.target.closest('[data-xvenue]');
      if (!b) return;
      S.xvenue = b.dataset.xvenue;
      showList();
      render();
      jumpTo($('#x-h'), true);
    });
    $('#x-active').addEventListener('click', e => {
      if (!e.target.closest('[data-clear=xvenue]')) return;
      S.xvenue = '';
      render();
      $('#x-h').focus({ preventScroll: true });  // 按下的按鈕已經消失，焦點移到展覽的標題
    });
    $('#rm-more').addEventListener('click', () => { showAllReminders = !showAllReminders; renderReminders(); });
    // 報名提醒的「＋加入行事曆」（Android 為連到 Google 日曆的連結，不經過這裡）
    $('#remind').addEventListener('click', e => {
      const b = e.target.closest('[data-rcal]');
      const r = b && remindList[Number(b.dataset.rcal)];
      if (r) downloadIcs([remindEvent(r)]);
    });
    // 展覽分頁
    $('#x-filters').addEventListener('submit', e => e.preventDefault());
    for (const el of $$('input[name=xc]')) el.addEventListener('change', () => { S.xcity = el.value; S.xvenue = ''; render(); });
    $('#x-all').addEventListener('change', e => { S.xall = e.target.checked; render(); });
    let xt = 0;
    $('#x-q').addEventListener('input', e => { clearTimeout(xt); xt = setTimeout(() => { S.xq = e.target.value; render(); }, 200); });
    // 「跳到活動列表」等連結：不改網址（網址用來記住分頁與地點），焦點移到列表的標題
    $('#skip').addEventListener('click', e => { e.preventDefault(); jumpTo(skipTarget(), false); });
    // 記住「今天稍早已結束」是否展開；打開活動的「詳情」時才產生加入行事曆與分享的按鈕（toggle 事件不會冒泡，在捕獲階段接收）
    $('#list').addEventListener('toggle', e => {
      if (e.target.classList.contains('pastbox')) { showPast = e.target.open; return; }
      if (!e.target.open) return;
      const box = e.target.querySelector(':scope > .acts');
      if (box && !box.firstChild) fillActs(box);
    }, true);
    // 活動列的收藏、詳情裡的加入行事曆與分享
    $('#list').addEventListener('click', e => {
      const f = e.target.closest('[data-fav]');
      if (f) { toggleFav(f.dataset.fav); return; }
      const c = e.target.closest('[data-ics]');
      const x = c && eventById(c.dataset.ics);
      if (x) {
        const ev = c.dataset.what === 'reg' ? regEvent(x) : calEvent(x);
        if (ev) downloadIcs([ev]);
        return;
      }
      const sh = e.target.closest('[data-share]');
      const y = sh && eventById(sh.dataset.share);
      if (y) shareEvent(y);
    });
    // 「收藏」：只看收藏的活動（不套用其他篩選，日期除外）；再按一次回到一般的列表
    $('#favs').addEventListener('click', () => {
      S.fav = !S.fav;
      if (S.fav) S.day = '';
      changed();
      if (S.fav) scrollToResults();
    });
    // 轉動手機或調整視窗寬度時：依新的寬度擺放報名提醒、近期休館，並調整報名提醒先顯示的項數，重畫場館卡片與地圖
    const relayout = () => { placePanels(); if (isAct(S.view)) renderReminders(); renderVenues(); };
    for (const mq of [narrow, phone]) {
      if (mq.addEventListener) mq.addEventListener('change', relayout); else if (mq.addListener) mq.addListener(relayout);
    }
  }
  function readHash() {
    let h = location.hash.slice(1);
    try { h = decodeURIComponent(h); } catch (e) { /* 網址片段格式錯誤時當成沒有指定 */ }
    const isLoc = id => id === 'all' || D.locs.some(l => l.id === id);
    // ?day=2026-12-25、?day=we：只看某天或本週末（展覽分頁的網址沒有日期，不改變活動分頁的設定）
    const qi = h.indexOf('?');
    const day = new URLSearchParams(qi < 0 ? '' : h.slice(qi + 1)).get('day') || '';
    h = qi < 0 ? h : h.slice(0, qi);
    const path = h.replace(/(^|\/)venues$/, '');
    if (path !== 'expo' && path !== 'art') {
      S.day = day === 'we' || (/^\d{4}-\d{2}-\d{2}$/.test(day) && day >= NOW.date && day <= addDays(NOW.date, 60)) ? day : '';
    }
    // 結尾的 /venues 表示「場館資訊」；沒有就是「活動排程」
    S.sub = /(^|\/)venues$/.test(h) ? 'venues' : 'list';
    h = h.replace(/(^|\/)venues$/, '');
    if (h === 'expo' || h === 'art') S.view = h;
    else if (h === 'paid' || h.startsWith('paid/')) { S.view = 'paid'; if (isLoc(h.slice(5))) S.loc = h.slice(5); }
    else if (isLoc(h)) { S.view = 'events'; S.loc = h; }
    if (!isLoc(S.loc)) S.loc = 'all';
    const v = D.venueById[S.venue];
    if (S.venue && !(v && nearHit(v.near) && venueInView(v))) S.venue = '';
    const xv = D.expo.venueById[S.xvenue];  // 換到另一個展覽分頁時取消「只看這館」
    if (S.xvenue && !(xv && xv.tab === S.view)) S.xvenue = '';
  }

  async function boot() {
    const status = $('#meta').firstElementChild;  // 頁首第一行先顯示載入進度
    const got = {};
    let waiting = true;  // 載入失敗後，其他仍在下載的檔案不要再改寫進度
    const track = name => n => {
      if (!waiting) return;
      got[name] = n;
      status.textContent = `載入資料中… ${num(Math.round(Object.values(got).reduce((a, b) => a + b, 0) / 1024))} KB`;
    };
    // 直接開啟展覽分頁（網址或上次的選擇）時展覽資料一起讀；有勾選入館時段（或孩子未滿 3 歲）時也一起讀
    const hp = location.hash.slice(1).split('?')[0];
    const h = hp.replace(/(^|\/)venues$/, '');
    const expoFirst = h === 'expo' || h === 'art' || (!h && !isAct(S.view));
    // 直接開啟場館資訊時，地圖的捷運與火車站資料（約 10 KB）和其他資料一起讀，第一個畫面就畫好地圖，下方的卡片不會被推下去
    if (/(^|\/)venues$/.test(hp)) ensureMaps();
    autoSpace();
    const spacesFirst = S.kinds.includes('space');
    let x, sp;
    try {
      let v, e;
      [v, e, x, sp] = await Promise.all([
        getJSON('data/venues.json', track('v')),
        getJSON('data/events.json', track('e')),
        expoFirst ? lazy('data/exhibitions.json', track('x')).catch(err => ({ error: err.message })) : null,
        spacesFirst ? lazy('data/spaces.json', track('s')).catch(() => null) : null,
      ]);
      waiting = false;
      D = prepare(v, e);
    } catch (err) {
      waiting = false;
      status.textContent = '資料載入失敗';
      showLoadError(err);
      return;
    }
    if (expoFirst) { D.expo = prepareExpo(x); expoStarted = true; }
    if (spacesFirst) { if (sp) addSpaces(sp); else D.spaces = 'error'; }
    readHash();
    syncControls();
    bindControls();
    renderSources();
    render();
    // 展覽資料等第一個畫面畫好之後再讀
    if (!expoStarted) requestAnimationFrame(() => setTimeout(ensureExpo, 0));
    window.addEventListener('hashchange', () => {
      const sub = S.sub;
      readHash();
      changed();
      if (S.sub !== sub) toContentTop();
    });
    setInterval(tick, 60000);
    // 回到這個分頁時（手機上常常隔了好幾個小時）：更新日期與時間，把這段時間內結束的場次收起來
    document.addEventListener('visibilitychange', () => { if (!document.hidden) tick(true); });
  }
  /* 每分鐘更新目前時間：換日時全部重畫；今天又有場次結束時，只在使用者沒有在看的時候重畫（避免清單在眼前跳動），
     其餘只更新報名提醒 */
  function tick(back = false) {
    const n = twNow();
    if (n.date !== NOW.date) { NOW = n; autoSpace(); syncControls(); render(); return; }
    if (n.time !== NOW.time) NOW = n;
    if ((back || document.hidden) && isAct(S.view) && (current.some(isPast) || D.events.some(x => x.g === 'upcoming' && regOpened(x)))) render();
    else renderReminders();
  }
  /* 讀不到活動資料：用一般的說明與「重新載入」按鈕代替技術訊息（技術細節寫在瀏覽器的主控台） */
  function showLoadError(err) {
    console.error('活動資料載入失敗：', err, '（直接開啟電腦上的檔案時，請改用本機伺服器，例如在 docs 資料夾執行 python3 -m http.server）');
    document.documentElement.classList.add('failed');
    $('#alerts').innerHTML = '<div class="alert" role="alert"><p>活動資料暫時無法載入，可能是網路不穩或網站正在更新，請稍後再試。</p>' +
      '<p class="alert-act"><button type="button" class="btn" id="reload">重新載入</button></p></div>';
    $('#reload').addEventListener('click', () => location.reload());
    $('#list').innerHTML = $('#xlist').innerHTML = $('#venues').innerHTML = '<p class="empty">資料暫時無法載入。</p>';
    for (const el of $$('#views small, #seg small, #locs b')) el.textContent = '—';
  }

  boot();
}
