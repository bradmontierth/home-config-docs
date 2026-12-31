'use strict';
// Desktop layouts (1000px and wider). Same data as the phone pages, arranged for a big screen.
const th = (cols, sort, key) => `<thead><tr>${cols.map(c => { const on = sort && sort.k === c.k; return `<th class="${c.r ? 'r' : ''}" ${on ? `aria-sort="${sort.up ? 'ascending' : 'descending'}"` : ''}>${sort ? `<button data-sort="${c.k}">${c.t}${on ? (sort.up ? ' ▲' : ' ▼') : ''}</button>` : c.t}</th>`; }).join('')}</tr></thead>`;
const table = (cols, rows, o = {}) => `<table class="grid-t">${th(cols, o.sort)}<tbody>${rows.map(x => `<tr class="${o.sel && o.sel === x.mac ? 'sel' : ''}">${cols.map((c, i) => { const v = c.v(x); return `<td class="${c.r ? 'r' : ''} ${c.c || ''}">${i === 0 && x.mac ? `<a href="${esc(dev(x.mac))}">${v}</a>` : v}</td>`; }).join('')}</tr>`).join('') || `<tr><td colspan="${cols.length}" class="dim">Nothing here.</td></tr>`}</tbody></table>`;
const panel = (title, body, more = '', cls = '') => `<section class="panel ${cls}"><div class="ph"><h2>${title}</h2>${more}</div>${body}</section>`;
const cell = (t, v, sub, st) => `<div class="kpi"><span class="dim">${t}</span><b>${v}</b><span class="${st === undefined ? 'dim' : 'st ' + (st ? 'good' : 'bad')}">${st === undefined ? '' : st ? '✓ ' : '✕ '}${sub}</span></div>`;
const inCols = [
  { t: 'Device', v: x => esc(x.name) }, { t: 'Network', v: x => esc(x.net) },
  { t: 'Tried to reach', c: 'nw', v: x => { const [to, p] = x.top[0]; return x.others > 50 ? `${num(x.others + 1)} different places, ${esc(p)}` : `${esc(to)}, ${esc(p)}${x.others ? ` <span class="dim">+${x.others} more</span>` : ''}`; } },
  { t: 'Attempts', r: 1, v: x => num(x.n) }, { t: 'Last', r: 1, v: x => ago(x.last) }];
const outCols = [
  { t: 'From', c: 'wide', v: x => esc(x.name) }, { t: 'What it is', v: x => x.ours ? 'Known device' : x.ts ? 'Looks like Tailscale' : x.nports >= 40 ? 'Scanner, 40+ doors' : x.nports > 3 ? `Scanner, ${x.nports} doors` : esc(x.ports.join(', ')) },
  { t: 'Attempts', r: 1, v: x => num(x.n) }, { t: 'Last', r: 1, v: x => ago(x.last) }];
const marks = { new: '<span class="st warn">+ New</span>', down: '<span class="st warn">○ Gone</span>', up: '<span class="st good">● Back</span>', bad: '<span class="st bad">✕ Problem</span>', ok: '<span class="st good">✓ Fixed</span>' };
const evCols = [{ t: 'What happened', c: 'wide', v: x => esc(x.text) }, { t: '', v: x => marks[x.kind] || '' }, { t: 'When', r: 1, v: x => `${day(x.t)} ${time(x.t)}` }];
const side = d => { const a = d.attention, bad = a.some(x => x.level === 'bad'); $('#side').innerHTML = `<span class="st ${bad ? 'bad' : a.length ? 'warn' : 'good'}">${bad ? '✕ Problem' : a.length ? `! ${a.length} to look at` : '✓ Healthy'}</span><span class="dim">${esc(d.gw.version?.split(' (')[0])}<br>Public ${esc(d.gw.wan_ip)}<br>Up ${dur(d.now - d.gw.boot)}</span>`; };
desk.home = async () => {
  const [d, b, e] = await Promise.all([get('home'), get('blocked?hours=24'), get('events?all=1')]), c = d.checks, a = d.attention, lt = d.latest, y = d.now - d.checked > 900;
  side(d);
  main.innerHTML = `${a.length ? `<div class="alerts">${a.map(x => `<${x.mac ? `a href="${esc(dev(x.mac))}"` : 'div'} class="alert ${x.level === 'bad' ? 'bad' : ''}"><b>${esc(x.title)}</b> ${esc(x.text || 'Last seen ' + ago(x.seen))}</${x.mac ? 'a' : 'div'}>`).join('')}</div>` : ''}
  <div class="kpis">${cell('Internet', d.gw.ping ? d.gw.ping.toFixed(0) + ' ms' : '–', d.gw.online ? 'Answering' : 'Not answering', !!d.gw.online)}${cell('Right now', lt ? `↓ ${lt.down.toFixed(0)}  ↑ ${lt.up.toFixed(0)}` : '–', 'Mbps')}${cell('Gateway', `${esc(c.temp ?? '?')}°C`, y ? 'Check is late' : `${esc(c.mem)}% memory free`, !y && c.gateway && c.drive === 'ONLINE')}${cell('Name lookups', c.dns && c.dns_backup ? '2 of 2' : c.dns || c.dns_backup ? '1 of 2' : '0 of 2', 'servers answering', !!(c.dns && c.dns_backup))}${cell('DHCP and VPN', +c.dhcp > 0 && +c.wg > 0 ? 'Running' : 'Stopped', 'services', +c.dhcp > 0 && +c.wg > 0)}${cell('Devices online', d.online, `of ${d.total} known`)}${cell('Blocked inside', num(d.inside), 'last 24 hours')}${cell('Refused outside', num(d.outside), 'last 24 hours')}</div>
  <div class="cols"><div>${panel('Internet use, last 24 hours', `<div class="chart" id="c"></div>`)}
  ${panel('Your devices, blocked', table(inCols, b.devices.slice(0, 10)), `<a href="#blocked">All ${b.devices.length}</a>`)}
  ${panel('From the internet, refused', table(outCols, b.outside.slice(0, 6)), `<a href="#blocked">Details</a>`)}</div>
  <div>${panel('VPN', table([{ t: 'Device', v: x => esc(x.name) }, { t: 'Status', v: x => d.now - x.seen < 200 ? '<span class="st good">● Connected</span>' : '<span class="st dim">○ Idle</span>' }, { t: 'Last connected', r: 1, v: x => x.seen ? ago(x.seen) : 'Not yet' }], d.vpn))}
  ${panel('Latest changes', table(evCols, e.slice(0, 8)), '<a href="#timeline">Timeline</a>')}
  ${panel('Nightly security check', `<p class="pad wrap">${esc(d.security.text || 'No report yet.')}</p>`, `<span class="dim">${ago(d.security.time)}</span>`)}</div></div>`;
  lines($('#c'), d.traffic);
};
const ipn = ip => ip.split('.').reduce((a, b) => a * 256 + +b, 0);
const devCols = [
  { k: 'name', t: 'Name', c: 'wide', v: x => esc(x.name), s: x => x.name.toLowerCase() }, { k: 'online', t: 'Status', v: x => x.online ? '<span class="st good">● Online</span>' : `<span class="st ${x.steady ? 'warn' : 'dim'}">○ Offline</span>`, s: x => x.online ? 0 : 1 },
  { k: 'net', t: 'Network', v: x => esc(x.net), s: x => x.net }, { k: 'ip', t: 'Address', v: x => esc(x.ip), s: x => ipn(x.ip) }, { k: 'vendor', t: 'Maker', c: 'mk', v: x => esc(x.vendor), s: x => x.vendor.toLowerCase() || '~' }, { k: 'mac', t: 'Hardware ID', c: 'hw', v: x => esc(x.mac), s: x => x.mac },
  { k: 'conns', t: 'Connections', r: 1, v: x => x.conns || '', s: x => x.conns }, { k: 'blocked', t: 'Blocked 24 h', r: 1, v: x => x.blocked ? num(x.blocked) : '', s: x => x.blocked }, { k: 'seen', t: 'Last seen', r: 1, v: x => x.seen ? ago(x.seen) : 'Not yet', s: x => x.seen }];
state.sort = { k: 'online', up: true };
desk.devices = desk.device = async mac => {
  const list = await get('devices'), nets = ['All', 'Main', 'IoT', 'NoT', 'Guest', 'Offline'];
  if (!$('#dt')) main.innerHTML = `<div class="bar"><input type="search" id="q" aria-label="Search devices" placeholder="Search name, address, maker or ID"><div class="chips">${nets.map(n => `<button>${n}</button>`).join('')}</div><span class="dim" id="cnt"></span></div><div class="split" id="split"><section class="panel" id="dt"></section><aside class="panel side-d" id="dp" hidden aria-label="Device details"></aside></div>`;
  const draw = () => {
    const q = state.q.toLowerCase(), o = state.sort, k = devCols.find(c => c.k === o.k);
    const l = list.filter(x => (state.net === 'All' || (state.net === 'Offline' ? !x.online : x.net === state.net)) && (!q || [x.name, x.host, x.ip, x.mac, x.vendor].join(' ').toLowerCase().includes(q)));
    l.sort((a, b) => { const x = k.s(a), y = k.s(b); return (x < y ? -1 : x > y ? 1 : 0) * (o.up ? 1 : -1) || a.name.localeCompare(b.name, 'en', { sensitivity: 'base' }); });
    $('#dt').innerHTML = table(devCols, l, { sort: o, sel: mac }); $('#cnt').textContent = `${l.length} shown, ${l.filter(x => x.online).length} online`;
    document.querySelectorAll('.bar .chips button').forEach(b => b.setAttribute('aria-pressed', b.textContent === state.net));
    document.querySelectorAll('[data-sort]').forEach(b => b.onclick = () => { const n = b.dataset.sort; state.sort = { k: n, up: o.k === n ? !o.up : !['conns', 'blocked', 'seen'].includes(n) }; draw(); $(`[data-sort="${n}"]`).focus(); });
  };
  const q = $('#q'); if (document.activeElement !== q) q.value = state.q; q.oninput = () => { state.q = q.value; draw(); };
  document.querySelectorAll('.bar .chips button').forEach(b => b.onclick = () => { state.net = b.textContent; draw(); }); draw();
  const p = $('#dp'); p.hidden = !mac; $('#split').classList.toggle('open', !!mac);
  if (mac && p.dataset.mac !== mac) { p.dataset.mac = mac; p.innerHTML = '<p class="empty">Loading…</p>'; p.scrollTop = 0; await pages.device(mac, p).catch(() => { p.innerHTML = '<p class="empty">Could not load this device.</p>'; }); }
  if (!mac) { p.dataset.mac = ''; p.innerHTML = ''; }
};
desk.blocked = async () => {
  const d = await get('blocked?hours=' + state.hours);
  main.innerHTML = `<div class="bar"><div class="chips">${[[1, 'Last hour'], [24, '24 hours'], [168, '7 days']].map(([h, t]) => `<button data-h="${h}" aria-pressed="${h === state.hours}">${t}</button>`).join('')}</div></div>
  <div class="cols stack"><div>${panel(`Your devices (${d.devices.length})`, table([...inCols.slice(0, 3), { t: 'Why it was blocked', v: x => esc(x.why) }, ...inCols.slice(3)], d.devices), `<span class="dim">${num(d.devices.reduce((a, x) => a + x.n, 0))} attempts</span>`)}<p class="dim note">Not counted: ${num(d.late)} leftover packets from connections that had already closed, and gadgets looking for each other on their own network. Both are harmless.</p></div>
  <div>${panel('From the internet', table(outCols, d.outside), `<span class="dim">${num(d.sources)} addresses refused</span>`)}${panel('What they look for most', table([{ t: 'Service', v: x => esc(x[0]) }, { t: 'Addresses', r: 1, v: x => num(x[1]) }, { t: 'Attempts', r: 1, v: x => num(x[2]) }], d.wanted))}</div></div>`;
  for (const b of document.querySelectorAll('[data-h]')) b.onclick = () => { state.hours = +b.dataset.h; go(); };
};
desk.timeline = async () => {
  const l = await get('events' + (state.all ? '?all=1' : ''));
  main.innerHTML = `<div class="bar"><div class="chips"><button id="im" aria-pressed="${!state.all}">Important</button><button id="al" aria-pressed="${state.all}">Everything</button></div></div>` + (l.length ? panel('Changes', table(evCols, l)) : panel('Changes', '<p class="pad dim">Nothing important has changed since this page started watching. “Everything” includes phones and gadgets coming and going.</p>'));
  $('#im').onclick = () => { state.all = false; go(); }; $('#al').onclick = () => { state.all = true; go(); };
};
const poll = () => { if (wide.matches && !document.hidden && !/^#?(home)?$/.test(location.hash)) get('home').then(side).catch(() => {}); };
poll(); setInterval(poll, 60000); wide.addEventListener('change', poll);
go();
