'use strict';
const $ = s => document.querySelector(s), main = $('#main');
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';');
const num = n => Math.round(n).toLocaleString('en-US');
const get = async p => { const r = await fetch('api/' + p); if (r.status === 401) { location.reload(); return new Promise(() => {}); } if (!r.ok) throw new Error(r.status === 403 ? 'Open this from the main network or the VPN.' : 'Could not load this. It retries on its own.'); return r.json(); };
const time = t => new Date(t * 1000).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' });
const day = t => { const d = new Date(t * 1000), n = new Date(); if (d.toDateString() === n.toDateString()) return 'Today'; n.setDate(n.getDate() - 1); return d.toDateString() === n.toDateString() ? 'Yesterday' : d.toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' }); };
const ago = t => { if (!t) return 'not seen yet'; const s = Date.now() / 1000 - t; if (s < 100) return 'just now'; if (s < 5400) return Math.round(s / 60) + ' min ago'; if (s < 129600) return Math.round(s / 3600) + ' h ago'; return Math.round(s / 86400) + ' days ago'; };
const dur = s => s < 5400 ? Math.round(s / 60) + ' min' : s < 172800 ? Math.round(s / 3600) + ' h' : Math.round(s / 86400) + ' days';
// A device opens on top of the page you are on: #blocked/device/<id>. Plain #device/<id> means the Devices page.
const route = h => { h = h || location.hash.slice(1) || 'home'; const m = /^(?:(.+)\/)?device\/(.+)$/.exec(h), base = m ? m[1] || 'devices' : h, i = base.indexOf('/'); return { h, base, p: i < 0 ? base : base.slice(0, i), a: i < 0 ? '' : decodeURIComponent(base.slice(i + 1)), mac: m ? decodeURIComponent(m[2]) : '' }; };
const dev = m => { const b = route().base; return `#${b === 'devices' ? '' : b + '/'}device/${encodeURIComponent(m)}`; };
const spans = { 1: 'last hour', 24: 'last 24 hours', 168: 'last 7 days' };
const row = (t, sub, v, href) => `<${href ? `a href="${esc(href)}"` : 'div'} class="row"><span class="t"><b>${t}</b>${sub ? `<span class="dim">${sub}</span>` : ''}</span><span class="v">${v ?? ''}</span></${href ? 'a' : 'div'}>`;
const card = rows => `<div class="card">${rows.join('') || '<p class="empty">Nothing here.</p>'}</div>`;
const ok = (g, a = '✓ OK', b = '✕ Problem') => `<span class="st ${g ? 'good' : 'bad'}">${g ? a : b}</span>`;
let state = { net: 'All', q: '', hours: 24, all: false };

function lines(el, data) {
  if (data.length < 2) { el.innerHTML = '<p class="empty">Recording has just started. The chart fills in over the next day.</p>'; return; }
  const W = Math.max(300, el.clientWidth - 28), H = 170, L = 34, R = 6, T = 8, B = 22, x0 = data[0][0], x1 = data.at(-1)[0];
  const peak = Math.max(1, ...data.flatMap(d => [d[1], d[2]])), p10 = 10 ** Math.floor(Math.log10(peak)), top = [1, 2, 2.5, 5, 10].map(m => m * p10).find(v => v >= peak);
  const X = t => L + (t - x0) / (x1 - x0) * (W - L - R), Y = v => T + (1 - v / top) * (H - T - B);
  const path = i => { let p = '', prev = 0; for (const d of data) { p += (prev && d[0] - prev < 1000 ? 'L' : 'M') + X(d[0]).toFixed(1) + ' ' + Y(d[i]).toFixed(1); prev = d[0]; } return p; };
  const ticks = [0, .5, 1].map(f => `<line class="grid" x1="${L}" x2="${W - R}" y1="${Y(top * f)}" y2="${Y(top * f)}"/><text x="${L - 6}" y="${Y(top * f) + 4}" text-anchor="end">${+(top * f).toPrecision(2)}</text>`).join('');
  const xs = [x0, x1].map((t, i) => `<text x="${X(t)}" y="${H - 4}" text-anchor="${i ? 'end' : 'start'}">${i ? 'now' : time(t)}</text>`).join('');
  el.innerHTML = `<div class="legend"><span><i style="background:var(--s1)"></i>Download</span><span><i style="background:var(--s2)"></i>Upload</span><span class="dim">Mbps, busiest minute in each 5</span></div><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Internet use over the last day. Peak ${peak.toFixed(0)} megabits per second. Hourly figures are in the table below.">${ticks}${xs}<path d="${path(2)}" fill="none" stroke="var(--s2)" stroke-width="2" stroke-linejoin="round"/><path d="${path(1)}" fill="none" stroke="var(--s1)" stroke-width="2" stroke-linejoin="round"/><line class="cross grid" y1="${T}" y2="${H - B}" visibility="hidden" style="stroke:var(--dim)"/></svg><div class="tip" hidden></div>`;
  const svg = el.querySelector('svg'), tip = el.querySelector('.tip'), cross = el.querySelector('.cross');
  const show = e => { const r = svg.getBoundingClientRect(), t = x0 + ((e.clientX - r.left) / r.width * W - L) / (W - L - R) * (x1 - x0), d = data.reduce((a, b) => Math.abs(b[0] - t) < Math.abs(a[0] - t) ? b : a), x = X(d[0]); cross.setAttribute('x1', x); cross.setAttribute('x2', x); cross.setAttribute('visibility', 'visible'); tip.hidden = false; tip.textContent = `${time(d[0])}  ↓ ${d[1].toFixed(1)}  ↑ ${d[2].toFixed(1)}`; const px = x / W * r.width + 14; tip.style.left = Math.max(4, Math.min(px - tip.offsetWidth / 2, el.clientWidth - tip.offsetWidth - 4)) + 'px'; };
  svg.onpointermove = svg.onpointerdown = show; svg.onpointerleave = () => { tip.hidden = true; cross.setAttribute('visibility', 'hidden'); };
}
function bars(el, data) {
  const W = Math.max(300, el.clientWidth - 28), H = 120, B = 20, T = 6, peak = Math.max(1, ...data.map(d => d[1])), w = W / data.length;
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Blocked attempts per hour over time, highest ${num(peak)}">${data.map((d, i) => { const h = d[1] ? Math.max(2, d[1] / peak * (H - B - T)) : 0, r = Math.min(4, h, w / 3); return `<path d="M${i * w + 1} ${H - B}v${-(h - r)}q0 ${-r} ${r} ${-r}h${w - 2 - 2 * r}q${r} 0 ${r} ${r}v${h - r}z" fill="var(--s1)"/><rect data-i="${i}" x="${i * w}" y="0" width="${w}" height="${H}" fill="transparent"/>`; }).join('')}<line class="grid" x1="0" x2="${W}" y1="${H - B}" y2="${H - B}"/><text x="0" y="${H - 4}">${data[1][0] - data[0][0] > 3600 ? day(data[0][0]) : time(data[0][0])}</text><text x="${W}" y="${H - 4}" text-anchor="end">now</text></svg><div class="tip" hidden></div>`;
  const svg = el.querySelector('svg'), tip = el.querySelector('.tip');
  svg.onpointermove = svg.onpointerdown = e => { const i = e.target.dataset?.i; if (i == null) return; tip.hidden = false; tip.textContent = `${data[1][0] - data[0][0] > 3600 ? day(data[i][0]) + ' ' : ''}${time(data[i][0])}: ${num(data[i][1])} blocked`; tip.style.left = Math.max(4, Math.min((+i + .5) / data.length * el.clientWidth - tip.offsetWidth / 2, el.clientWidth - tip.offsetWidth - 4)) + 'px'; tip.style.top = '4px'; };
  svg.onpointerleave = () => { tip.hidden = true; };
}
const alerts = a => a.length ? `<div class="alerts">${a.map(x => `<${x.mac ? `a href="${esc(dev(x.mac))}"` : 'div'} class="alert ${x.level === 'bad' ? 'bad' : ''}"><b>${esc(x.title)}</b> ${esc(x.text || 'Last seen ' + ago(x.seen))}</${x.mac ? 'a' : 'div'}>`).join('')}</div>` : '';
// The front of a switch: service lights, then one port per known device, lit when it is online.
function plate(d, devs) {
  const c = d.checks, a = d.attention, bad = a.some(x => x.level === 'bad'), late = d.now - d.checked > 900, lt = d.latest;
  const led = (on, name, val) => `<li class="${on ? '' : 'off'}"><i></i><span>${name}</span><b>${val}</b></li>`;
  const groups = ['Main', 'NoT', 'IoT', 'Guest'].map(n => [n, devs.filter(x => x.net === n).sort((x, y) => y.online - x.online || y.steady - x.steady || x.name.localeCompare(y.name))]).filter(g => g[1].length);
  return `<section class="plate" aria-label="Network status"><div class="ptop"><div><h2>${bad ? 'Something is wrong' : a.length ? `Running fine, ${a.length} ${a.length === 1 ? 'thing' : 'things'} to look at` : 'All running'}</h2><p>${lt ? `${lt.down.toFixed(0)} Mbps down, ${lt.up.toFixed(0)} up` : 'Measuring speed'}</p></div>
  <ul class="leds">${led(d.gw.online, 'Internet', d.gw.online && d.gw.ping ? d.gw.ping.toFixed(0) + ' ms' : 'no answer')}${led(c.gateway && c.drive === 'ONLINE' && !late, 'Gateway', late ? 'check is late' : esc(Math.round(c.temp)) + '°C')}${led(c.dns && c.dns_backup, 'DNS', `${+!!c.dns + +!!c.dns_backup} of 2`)}${led(+c.dhcp > 0, 'DHCP', +c.dhcp > 0 ? 'on' : 'stopped')}${led(+c.wg > 0, 'WireGuard', +c.wg > 0 ? 'on' : 'stopped')}</ul></div>
  <div class="ports">${groups.map(([n, l]) => `<div class="grp"><p><b>${n}</b> ${l.filter(x => x.online).length} of ${l.length} on</p><div class="jacks" role="img" aria-label="${n}: ${l.filter(x => x.online).length} of ${l.length} devices online. The Devices page has the full list.">${l.map(x => `<a tabindex="-1" href="${esc(dev(x.mac))}" class="${x.online ? 'on' : x.steady ? 'lost' : ''}" title="${esc(x.name)}${x.online ? '' : ', offline'}"></a>`).join('')}</div></div>`).join('')}</div></section>`;
}
const pages = {
  async home() {
    const d = await get('home'), c = d.checks, a = d.attention, hour = {};
    for (const [t, x, y] of d.traffic) { const k = Math.floor(t / 3600) * 3600, h = hour[k] ??= [0, 0]; h[0] = Math.max(h[0], x); h[1] = Math.max(h[1], y); }
    const devs = await get('devices');
    main.innerHTML = `${plate(d, devs)}${alerts(a)}
    <h2>Blocked, last 24 hours</h2><div class="two"><a class="card pad" href="#blocked"><p class="n">${num(d.inside)}</p><p class="dim">attempts by your own devices</p></a><a class="card pad" href="#blocked/outside"><p class="n">${num(d.outside)}</p><p class="dim">knocks from the internet</p></a></div>${d.now - d.start < 86400 ? `<p class="dim" style="margin-top:6px">Counting since ${day(d.start).replace(/^(Today|Yesterday)$/, c => c.toLowerCase())} ${time(d.start)}, after the gateway swap.</p>` : ''}
    <h2>Internet use</h2><div class="card"><div class="chart" id="c"></div><details><summary>Show hourly peaks as a table</summary><table><tr><th>Hour</th><th>Down Mbps</th><th>Up Mbps</th></tr>${Object.entries(hour).reverse().map(([t, v]) => `<tr><td>${time(+t)}</td><td>${v[0].toFixed(1)}</td><td>${v[1].toFixed(1)}</td></tr>`).join('')}</table></details></div>
    <h2>VPN</h2>${card(d.vpn.map(v => { const on = d.now - v.seen < 200; return row(esc(v.name), v.seen ? `Last connected ${ago(v.seen)}` : 'Has not connected since the gateway last started', `<span class="st ${on ? 'good' : 'dim'}">${on ? '● Connected' : '○ Idle'}</span>`, dev(v.mac)); }))}
    <h2>Nightly security check</h2><div class="card pad"><p class="wrap">${esc(d.security.text || 'No report yet.')}</p><p class="dim" style="margin-top:8px">Reviewed ${ago(d.security.time)}. Items above may have been fixed since.</p></div>`;
    lines($('#c'), d.traffic);
  },
  async devices() {
    const list = await get('devices'), nets = ['All', 'Main', 'IoT', 'NoT', 'Guest', 'Offline'];
    const draw = () => { const q = state.q.toLowerCase(), l = list.filter(x => (state.net === 'All' || (state.net === 'Offline' ? !x.online : x.net === state.net)) && (!q || [x.name, x.host, x.ip, x.mac, x.vendor].join(' ').toLowerCase().includes(q))).sort((a, b) => b.online - a.online || a.name.localeCompare(b.name, 'en', { sensitivity: 'base' })); $('#l').innerHTML = `<p class="dim" style="margin:0 0 8px">${l.length} shown, ${l.filter(x => x.online).length} online</p>` + card(l.map(x => row(esc(x.name), `${esc(x.net)} · ${esc(x.ip)}${x.vendor ? ' · ' + esc(x.vendor) : ''}`, x.online ? '<span class="st good">● Online</span>' : `<span class="st ${x.steady ? 'warn' : 'dim'}">○ ${x.seen ? ago(x.seen) : 'Offline'}</span>`, dev(x.mac)))); };
    if (!$('#q')) { main.innerHTML = `<input type="search" id="q" aria-label="Search devices" placeholder="Search by name, address or maker"><div class="chips">${nets.map(n => `<button aria-pressed="${n === state.net}">${n}</button>`).join('')}</div><div id="l"></div>`; $('#q').value = state.q; }
    $('#q').oninput = e => { state.q = e.target.value; draw(); };
    for (const b of document.querySelectorAll('.chips button')) b.onclick = () => { state.net = b.textContent; document.querySelectorAll('.chips button').forEach(x => x.setAttribute('aria-pressed', x === b)); draw(); };
    draw();
  },
  async device(mac, el = main) {
    const r = route(), first = r.p === 'blocked', hrs = first ? state.hours : 24, d = await get(`device?mac=${encodeURIComponent(mac)}&hours=${hrs}`), now = Date.now() / 1000;
    const dest = (x, names) => esc(names?.[x.ip] || x.to), join = (l, names) => { const m = new Map(); for (const x of l) { const n = names?.[x.ip] || x.to, k = n + '|' + x.port, o = m.get(k); if (o) { o.n += x.n; o.last = Math.max(o.last || 0, x.last || 0) || undefined; o.more++; } else m.set(k, { ...x, more: 0 }); } return [...m.values()].sort((a, b) => b.n - a.n); }, list = (l, names) => card(join(l, names).map(x => row(dest(x, names), `${esc(x.port)} · ${x.more ? x.more + 1 + ' addresses' : esc(x.ip)}${x.why ? '<br>' + esc(x.why) : ''}`, x.last ? `${num(x.n)}<span class="dim">${ago(x.last)}</span>` : `${x.n}`)));
    if (route().mac !== mac) return;
    const facts = `<div class="card pad" style="margin-top:12px"><dl><dt>Network</dt><dd>${esc(d.net)}</dd><dt>Address</dt><dd>${esc(d.ip)}</dd>${d.vpn ? '' : `<dt>Hardware ID</dt><dd>${esc(d.mac)}</dd><dt>Maker</dt><dd>${esc(d.vendor || 'Unknown')}</dd>`}${d.host && d.host !== d.name ? `<dt>Calls itself</dt><dd>${esc(d.host)}</dd>` : ''}${d.wg ? `<dt>Connecting from</dt><dd>${esc(d.wg[1])}</dd><dt>Sent to it</dt><dd>${(d.wg[4] / 1e6).toFixed(0)} MB</dd><dt>Received from it</dt><dd>${(d.wg[3] / 1e6).toFixed(0)} MB</dd>` : `<dt>Open connections</dt><dd>${d.conns}</dd>`}</dl></div>`;
    const refused = `<h2>Blocked, ${spans[hrs]}: ${num(d.blockedN)}</h2>${!d.blockedN ? '<div class="card"><p class="empty">Nothing blocked.</p></div>' : d.hours.length ? '<div class="card"><div class="chart" id="b"></div></div>' : ''}${d.blocked.length ? '<h2>Where it tried to go</h2><div id="bl"></div>' : ''}`;
    el.innerHTML = `<a class="back" href="#${esc(r.base)}">${el === main ? '‹ ' + ({ home: 'Home', blocked: 'Blocked', timeline: 'Timeline' }[r.p] || 'Devices') : '✕ Close'}</a><h3>${esc(d.name)}</h3><p>${d.vpn ? `<span class="st ${now - d.seen < 200 ? 'good' : 'dim'}">${now - d.seen < 200 ? '● Connected' : '○ Idle'}</span>` : d.online ? '<span class="st good">● Online</span>' : `<span class="st warn">○ Offline</span>`} <span class="dim">Last seen ${ago(d.seen)}</span></p>
    ${first ? refused + '<h2>About this device</h2>' + facts : facts + refused}
    <h2>Connected to right now</h2><div id="lv"></div><h2>Recent lookups</h2><div id="dns"><div class="card"><p class="empty">Reading the lookup history. This can take 10 seconds for a quiet device.</p></div></div>
    ${d.events.length ? `<h2>History</h2>${card(d.events.map(e => row(esc(e.text), '', `<span class="dim">${day(e.t)} ${time(e.t)}</span>`)))}` : ''}`;
    if ($('#b')) bars($('#b'), d.hours);
    const dns = $('#dns'); // gone once another device is opened
    const fill = n => { if ($('#bl')) $('#bl').innerHTML = list(d.blocked, n); if ($('#lv')) $('#lv').innerHTML = d.live.length ? list(d.live, n) : '<div class="card"><p class="empty">No open connections through the gateway.</p></div>'; }; fill();
    get('dns?mac=' + encodeURIComponent(mac)).then(x => { if (!dns.isConnected) return; fill(x.ipn); dns.innerHTML = x.sites.length ? card(x.sites.map(s => row(esc(s[0]), 'Last ' + ago(Date.parse(s[2]) / 1000), `${num(s[1])}${s[3] ? '<span class="dim">blocked by AdGuard</span>' : ''}`))) + `<p class="dim" style="margin-top:6px">From its latest ${num(x.count)} lookups, since ${day(Date.parse(x.oldest) / 1000)} ${time(Date.parse(x.oldest) / 1000)}. Lookups answered by the backup server are not included.</p>` : '<div class="card"><p class="empty">No lookups recorded on the main DNS server.</p></div>'; }).catch(() => { dns.innerHTML = '<div class="card"><p class="empty">AdGuard did not answer.</p></div>'; });
  },
  async blocked(sub) {
    const d = await get('blocked?hours=' + state.hours), out = sub === 'outside';
    main.innerHTML = `<div class="chips"><button data-s="" aria-pressed="${!out}">Your devices</button><button data-s="outside" aria-pressed="${out}">From the internet</button></div><div class="chips">${[[1, 'Last hour'], [24, '24 hours'], [168, '7 days']].map(([h, t]) => `<button data-h="${h}" aria-pressed="${h === state.hours}">${t}</button>`).join('')}</div>` + (out ?
      `<p class="dim" style="margin-bottom:8px">${num(d.sources)} outside addresses tried to get in and were refused. This is normal background noise on the internet.</p>${card(d.outside.map(o => row(esc(o.name), (o.ours ? 'Known Tailscale device, trying to connect directly' : o.ts ? 'Looks like a Tailscale device, not an attacker' : `Tried ${o.nports >= 40 ? '40 or more doors' : o.nports > 3 ? o.nports + ' doors' : esc(o.ports.join(', '))}`) + (o.name === o.ip ? '' : ' · ' + esc(o.ip)), `${num(o.n)}<span class="dim">${ago(o.last)}</span>`)))}<h2>What they look for most</h2>${card(d.wanted.map(w => row(esc(w[0]), '', `${num(w[1])} addresses`)))}` :
      `<p class="dim" style="margin-bottom:8px">Your devices that tried to go somewhere the firewall does not allow. Tap one for details.</p>${card(d.devices.map(x => { const [to, p] = x.top[0]; return row(esc(x.name), `${x.places ? `${esc(p)}, ${num(x.places)} different places` : `Mostly ${esc(to)}, ${esc(p)}`}<br>${esc(x.why)}`, `${num(x.n)}<span class="dim">${ago(x.last)}</span>`, x.mac && dev(x.mac)); }))}${d.late ? `<p class="dim" style="margin-top:8px">Not counted: ${num(d.late)} leftover packets from connections that had already closed, and gadgets looking for each other on their own network. Both are harmless.</p>` : ''}`);
    for (const b of document.querySelectorAll('[data-h]')) b.onclick = () => { state.hours = +b.dataset.h; go(); };
    for (const b of document.querySelectorAll('[data-s]')) b.onclick = () => { location.hash = b.dataset.s ? 'blocked/outside' : 'blocked'; };
  },
  async timeline() {
    const l = await get('events' + (state.all ? '?all=1' : '')), g = {}; for (const e of l) (g[day(e.t)] ??= []).push(e);
    const mark = { new: '<span class="st warn">+ New</span>', down: '<span class="st warn">○ Gone</span>', up: '<span class="st good">● Back</span>', bad: '<span class="st bad">✕ Problem</span>', ok: '<span class="st good">✓ Fixed</span>' };
    main.innerHTML = `<div class="chips"><button id="im" aria-pressed="${!state.all}">Important</button><button id="al" aria-pressed="${state.all}">Everything</button></div>` + (l.length ? Object.entries(g).map(([k, v]) => `<h2>${k}</h2>${card(v.map(e => row(esc(e.text), time(e.t), mark[e.kind] || '', e.mac && dev(e.mac))))}`).join('') : '<div class="card"><p class="empty">Nothing has changed since this page started watching. New devices, always-on devices that go quiet, and gateway problems show up here.</p></div>');
    $('#im').onclick = () => { state.all = false; go(); }; $('#al').onclick = () => { state.all = true; go(); };
  }
};
const wide = matchMedia('(min-width:1000px)'), desk = {}, pick = p => (wide.matches && desk[p]) || pages[p] || (wide.matches && desk.home) || pages.home;
const drawer = document.body.appendChild(Object.assign(document.createElement('aside'), { id: 'drawer', className: 'side-d', hidden: true })); drawer.setAttribute('aria-label', 'Device details');
// Desktop: the device panel sits beside the current page, which stays as it is. Phone: the device is its own page and Back returns to the same spot.
const mark = () => { const m = route().mac; for (const a of main.querySelectorAll('.grid-t td a')) a.closest('tr').classList.toggle('sel', !!m && route(a.hash.slice(1)).mac === m); };
async function showDevice(r) {
  const on = wide.matches && !!r.mac, key = on ? r.mac + (r.p === 'blocked' ? state.hours : '') : '';
  drawer.hidden = !on; document.body.classList.toggle('open', on); document.body.dataset.page = r.p; mark();
  if (drawer.dataset.key === key) return;
  const same = on && drawer.dataset.key?.startsWith(r.mac); drawer.dataset.key = key; if (!on) { drawer.innerHTML = ''; return; }
  if (!same) { drawer.innerHTML = '<p class="empty">Loading…</p>'; drawer.scrollTop = 0; }
  await pages.device(r.mac, drawer).catch(() => { if (drawer.dataset.key === key) { drawer.innerHTML = `<a class="back" href="#${esc(r.base)}">✕ Close</a><p class="empty">Could not load this device.</p>`; drawer.dataset.key = ''; } });
}
wide.addEventListener('change', () => { shown = ''; main.innerHTML = ''; go(); });
let run = 0, shown = ''; const spot = {};
async function go(auto) {
  const id = ++run, r = route(), full = r.mac && !wide.matches, view = full ? r.h : r.base, fresh = shown !== view;
  for (const l of document.querySelectorAll('nav a')) { const on = l.hash === '#' + (r.p in pages ? r.p : 'home'); on ? l.setAttribute('aria-current', 'page') : l.removeAttribute('aria-current'); }
  if (auto === 'nav' && !fresh) return showDevice(r); // only the panel changed
  if (fresh) { main.innerHTML = '<p class="empty">Loading…</p>'; }
  showDevice(r);
  try { const y = scrollY; await (full ? pages.device(r.mac) : pick(r.p)(r.a)); if (id !== run) return go(); mark(); if (fresh) { scrollTo(0, full ? 0 : spot[view] || 0); if (shown) main.focus({ preventScroll: true }); } else scrollTo(0, y); shown = view; $('#stamp').textContent = 'Updated ' + time(Date.now() / 1000); }
  catch (e) { if (id === run) { if (fresh) main.innerHTML = `<p class="empty">${esc(e.message)}</p>`; $('#stamp').textContent = 'Update failed'; } }
}
let from = route();
addEventListener('hashchange', () => { const r = route(); if (!r.mac && from.base !== r.base) spot[r.base] = 0; from = r; go('nav'); });
main.addEventListener('click', e => { const a = e.target.closest('a[href*="device/"]'); if (a && !wide.matches && !route().mac) spot[route().base] = scrollY; });
addEventListener('keydown', e => { if (e.key === 'Escape' && !drawer.hidden) location.hash = route().base; });
$('#out').onclick = async () => { await fetch('api/logout', { method: 'POST' }).catch(() => {}); location.reload(); };
setInterval(() => { if (!document.hidden && !document.querySelector('details[open]') && (wide.matches || !route().mac)) go(true); }, 30000);
document.addEventListener('visibilitychange', () => { if (!document.hidden) go(true); });
