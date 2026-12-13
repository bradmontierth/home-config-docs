const picker = document.getElementById("picker");
const drop = document.getElementById("drop");
const bar = document.getElementById("bar");
const msg = document.getElementById("msg");
const filesEl = document.getElementById("files");
const countEl = document.getElementById("count");
const askEl = document.getElementById("ask");
const startBtn = document.getElementById("start");

const selected = new Set();

function authQuery() {
  const token = new URLSearchParams(window.location.search).get("token");
  return token ? `?token=${encodeURIComponent(token)}` : "";
}
document.getElementById("homeLink").href = `/${authQuery()}`;

function say(text, cls = "") {
  msg.textContent = text;
  msg.className = cls;
}

function fmtSize(n) {
  if (n >= 1048576) return `${(n / 1048576).toFixed(1)} MB`;
  if (n >= 1024) return `${Math.round(n / 1024)} KB`;
  return `${n} B`;
}

function fmtTime(sec) {
  return new Date(sec * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

function updateStart() {
  startBtn.disabled = selected.size === 0 || !askEl.value.trim();
}

async function copy(text, btn) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
  }
  const old = btn.textContent;
  btn.textContent = "Copied";
  setTimeout(() => (btn.textContent = old), 1200);
}

function render(files) {
  filesEl.textContent = "";
  countEl.textContent = files.length ? `(${files.length}, last 14 days)` : "";
  if (!files.length) {
    filesEl.innerHTML = '<p class="up-muted">Nothing uploaded yet.</p>';
  }
  for (const f of files) {
    const row = document.createElement("div");
    row.className = "file";
    const box = document.createElement("input");
    box.type = "checkbox";
    box.checked = selected.has(f.path);
    box.addEventListener("change", () => {
      box.checked ? selected.add(f.path) : selected.delete(f.path);
      updateStart();
    });
    const info = document.createElement("div");
    const name = document.createElement("div");
    name.className = "name";
    name.textContent = f.name;
    const meta = document.createElement("div");
    meta.className = "meta";
    meta.textContent = `${fmtSize(f.size)} · ${fmtTime(f.modified)}`;
    info.append(name, meta);
    const btn = document.createElement("button");
    btn.type = "button";
    btn.textContent = "Copy path";
    btn.addEventListener("click", () => copy(f.path, btn));
    row.append(box, info, btn);
    filesEl.appendChild(row);
  }
  updateStart();
}

async function refresh() {
  const res = await fetch(`/api/uploads${authQuery()}`);
  if (!res.ok) throw new Error(await res.text());
  const data = await res.json();
  for (const p of [...selected]) {
    if (!data.files.some((f) => f.path === p)) selected.delete(p);
  }
  render(data.files);
}

function upload(fileList) {
  const files = [...fileList];
  if (!files.length) return;
  const form = new FormData();
  for (const f of files) form.append("files", f, f.name);
  const xhr = new XMLHttpRequest();
  xhr.open("POST", `/api/uploads${authQuery()}`);
  bar.hidden = false;
  bar.value = 0;
  say(`Uploading ${files.length} file${files.length > 1 ? "s" : ""}…`);
  xhr.upload.onprogress = (e) => {
    if (e.lengthComputable) bar.value = Math.round((e.loaded / e.total) * 100);
  };
  xhr.onload = async () => {
    bar.hidden = true;
    let data = {};
    try {
      data = JSON.parse(xhr.responseText);
    } catch {}
    if (xhr.status >= 400) {
      say(`Upload failed: ${data.detail || xhr.status}`, "err");
      return;
    }
    for (const f of data.files || []) selected.add(f.path);
    say(`Uploaded ${(data.files || []).map((f) => f.name).join(", ")}`, "ok");
    await refresh();
  };
  xhr.onerror = () => {
    bar.hidden = true;
    say("Upload failed: network error", "err");
  };
  xhr.send(form);
}

picker.addEventListener("change", () => {
  upload(picker.files);
  picker.value = "";
});
for (const ev of ["dragenter", "dragover"]) {
  drop.addEventListener(ev, (e) => {
    e.preventDefault();
    drop.classList.add("over");
  });
}
for (const ev of ["dragleave", "drop"]) {
  drop.addEventListener(ev, () => drop.classList.remove("over"));
}
drop.addEventListener("drop", (e) => {
  e.preventDefault();
  upload(e.dataTransfer.files);
});
askEl.addEventListener("input", updateStart);

startBtn.addEventListener("click", async () => {
  const paths = [...selected];
  const text = `${askEl.value.trim()}\n\nAttached files (on the Beelink, readable directly):\n${paths.map((p) => `- ${p}`).join("\n")}`;
  startBtn.disabled = true;
  say("Starting session…");
  try {
    const res = await fetch(`/api/sessions${authQuery()}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text,
        agent: document.getElementById("agent").value,
        mode: document.getElementById("mode").value,
      }),
    });
    if (!res.ok) throw new Error(await res.text());
    const data = await res.json();
    say(`Session ${data.session_id} started. Follow it in the Home Agent app.`, "ok");
    askEl.value = "";
    selected.clear();
    await refresh();
  } catch (err) {
    say(`Could not start session: ${err.message}`, "err");
    updateStart();
  }
});

refresh().catch((err) => say(`Could not load files: ${err.message}`, "err"));
