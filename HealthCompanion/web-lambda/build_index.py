"""Derive the hosted index.html from web-ui/index.html: Cognito login, bearer token, buffered replies."""

from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "web-ui" / "index.html"
DST = Path(__file__).resolve().parent / "index.html"
html = SRC.read_text(encoding="utf-8")


def replace_once(old: str, new: str) -> None:
    global html
    assert html.count(old) == 1, f"marker not unique/found: {old[:60]!r}"
    html = html.replace(old, new)


# --- CSS: login overlay --------------------------------------------------------
replace_once("</style>", """
  /* ---------- sign-in overlay ---------- */
  .gate { position: fixed; inset: 0; z-index: 5; display: grid; place-items: center; background: rgba(7,11,22,0.86); backdrop-filter: blur(8px); }
  .gate.hide { display: none; }
  .card { width: min(420px, 92vw); background: var(--panel-solid); border: 1px solid var(--border-strong); border-radius: var(--radius); padding: 26px; box-shadow: var(--shadow); }
  .card h2 { margin: 0 0 6px; font-size: 20px; }
  .card p { margin: 0 0 16px; color: var(--muted); font-size: 13px; line-height: 1.5; }
  .card input { width: 100%; margin-bottom: 10px; background: var(--bg-soft); color: var(--text); border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px; font-size: 14px; font-family: var(--font); }
  .card input:focus { outline: none; border-color: var(--brand); }
  .card button { width: 100%; border: 0; border-radius: 12px; padding: 12px; font-weight: 700; font-family: var(--font); cursor: pointer; background: linear-gradient(140deg, var(--brand), var(--brand-2)); color: #05121a; font-size: 14px; }
  .card .err { color: var(--emergency); font-size: 12.5px; min-height: 16px; margin-top: 8px; }
  .signout { border: 1px solid var(--border); background: transparent; color: var(--muted); border-radius: 10px; padding: 7px 11px; font-size: 12px; cursor: pointer; font-family: var(--font); }
  .signout:hover { border-color: var(--brand); color: var(--text); }
</style>""")

# --- HTML: overlay + sign-out button ------------------------------------------
replace_once('  <div class="app">\n    <header class="top">', """  <div class="gate" id="gate">
    <form class="card" id="gateForm">
      <h2 id="gateTitle">Sign in</h2>
      <p id="gateHint">Use the account your team created for the demo. Your name becomes the memory actor.</p>
      <input id="gEmail" type="email" placeholder="Email" autocomplete="username" required />
      <input id="gPassword" type="password" placeholder="Password" autocomplete="current-password" required />
      <input id="gNewPassword" type="password" placeholder="Choose a new password" autocomplete="new-password" style="display:none" />
      <button type="submit" id="gateBtn">Sign in</button>
      <div class="err" id="gateErr"></div>
    </form>
  </div>

  <div class="app">
    <header class="top">""")
replace_once('      <div class="spacer"></div>\n      <div class="lang-toggle"',
             '      <div class="spacer"></div>\n      <button class="signout" id="signout" type="button" onclick="signOut()">Sign out</button>\n      <div class="lang-toggle"')
replace_once('<option value="PAT-03">Patient PAT-03</option>', '<option value="PAT-03">Omar · no history (AR)</option>')

# --- i18n: no dev-server wording ---------------------------------------------------
replace_once('online: "Agent online", offline: "Agent offline — start `agentcore dev`",',
             'online: "Agent online · AgentCore Runtime", offline: "Agent unreachable",')
replace_once('online: "المساعد متصل", offline: "المساعد غير متصل — شغّل agentcore dev",',
             'online: "المساعد متصل", offline: "تعذّر الوصول إلى المساعد",')

# --- JS: auth + buffered chat ----------------------------------------------------------
start = html.index("// ---------- send + stream ----------")
end = html.index("function finish()")
html = html[:start] + r"""// ---------- auth ----------
let token = sessionStorage.getItem("hc_token") || "";
let actor = sessionStorage.getItem("hc_actor") || "";
let challengeSession = null;
function showGate(show) { $("gate").classList.toggle("hide", !show); }
function signOut() { token = ""; actor = ""; sessionStorage.clear(); showGate(true); }
$("gateForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = { email: $("gEmail").value.trim() };
  if (challengeSession) { body.session = challengeSession; body.new_password = $("gNewPassword").value; }
  else { body.password = $("gPassword").value; }
  $("gateErr").textContent = ""; $("gateBtn").disabled = true;
  try {
    const r = await fetch("/api/auth", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || ("HTTP " + r.status));
    if (j.challenge === "NEW_PASSWORD_REQUIRED") {
      challengeSession = j.session;
      $("gateTitle").textContent = "Choose a new password";
      $("gateHint").textContent = "First sign-in: set a permanent password (10+ characters, upper, lower, number).";
      $("gPassword").style.display = "none"; $("gNewPassword").style.display = "";
      $("gateBtn").textContent = "Set password";
      return;
    }
    token = j.access_token; actor = j.actor;
    sessionStorage.setItem("hc_token", token); sessionStorage.setItem("hc_actor", actor);
    showGate(false); refreshStatus();
  } catch (err) { $("gateErr").textContent = err.message; }
  finally { $("gateBtn").disabled = false; }
});

// ---------- send (buffered: Function URLs cannot stream from Python) ----------
async function send(prompt) {
  if (busy || !prompt.trim()) return;
  if (!token) { showGate(true); return; }
  busy = true; $("send").disabled = true;
  addMessage("user", prompt);
  $("input").value = ""; autoGrow();

  const bubble = addMessage("bot", "");
  const cursor = document.createElement("span");
  cursor.className = "cursor";
  bubble.appendChild(cursor);

  const payload = { prompt, session_id: sessionId, language: lang };
  const pid = $("patient").value;
  if (pid) payload.patient_id = pid;

  try {
    const resp = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json", "Authorization": "Bearer " + token },
      body: JSON.stringify(payload),
    });
    const j = await resp.json().catch(() => ({ error: "HTTP " + resp.status }));
    if (resp.status === 401) { cursor.remove(); bubble.textContent = I18N[lang].errPrefix + (j.error || "sign in"); signOut(); finish(); return; }
    if (!resp.ok) { cursor.remove(); bubble.textContent = I18N[lang].errPrefix + (j.error || resp.status); finish(); return; }
    const full = j.reply || "…";
    if (/🚨|998/.test(full)) {
      bubble.parentElement.classList.add("emergency");
      bubble.parentElement.querySelector(".avatar").textContent = "🚨";
    }
    cursor.remove();
    bubble.textContent = full;
    scrollDown();
  } catch (e) {
    cursor.remove();
    bubble.textContent = I18N[lang].errPrefix + e.message;
  }
  finish();
}

""" + html[end:]

# status line shows the signed-in actor
replace_once('if (agentOnline) { dot.className = "dot ok"; txt.textContent = I18N[lang].online; }',
             'if (new URLSearchParams(location.search).get("preview")) agentOnline = true;\n'
             '  if (agentOnline) { dot.className = "dot ok"; txt.textContent = I18N[lang].online + (actor ? " · " + actor : ""); }')
# boot: show gate unless a token exists
replace_once('setLang("en");\nrefreshStatus();',
             '// ?lang=ar opens in Arabic; ?preview=1 hides the sign-in gate for screenshots (chat still needs a token)\n'
             'const _qs = new URLSearchParams(location.search);\n'
             'setLang(_qs.get("lang") === "ar" ? "ar" : "en");\n'
             'showGate(!token && !_qs.get("preview"));\n'
             'refreshStatus();')

DST.write_text(html, encoding="utf-8")
print("wrote", DST, len(html), "bytes")
