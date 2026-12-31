'use strict';
const $ = s => document.querySelector(s), first = document.body.dataset.mode === 'setup', err = t => { $('#err').textContent = t; }, btn = $('#f button');
if (first) {
  $('#why').textContent = 'First time here. Choose a password of 10 characters or more.'; btn.textContent = 'Set password';
  for (const s of ['#cb', '#ab']) $(s).hidden = false;
  $('#pw').autocomplete = 'new-password'; $('#code').required = $('#again').required = true;
}
$(first ? '#code' : '#pw').focus();
$('#f').onsubmit = async e => {
  e.preventDefault(); err('');
  const password = $('#pw').value;
  if (first && password.length < 10) return err('Use at least 10 characters.');
  if (first && password !== $('#again').value) return err('The two passwords do not match.');
  btn.disabled = true;
  try {
    const r = await fetch(first ? 'api/setup' : 'api/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ password, code: $('#code').value }) });
    if (r.ok) return location.reload();
    err((await r.json()).error);
  } catch { err('Could not reach the console. Try again.'); }
  btn.disabled = false;
};
