"""Build the public recorded demo (docs/index.html, served by GitHub Pages).

Takes the chat page from web-ui/index.html and swaps the live-agent calls for a
scripted replay of responses captured while the agent was deployed (replay.js).
"""

from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "web-ui" / "index.html"
DST = HERE.parents[1] / "docs" / "index.html"

html = SRC.read_text(encoding="utf-8").replace("\r\n", "\n")
css = (HERE / "replay.css").read_text(encoding="utf-8").replace("\r\n", "\n")
js = (HERE / "replay.js").read_text(encoding="utf-8").replace("\r\n", "\n")


def replace_once(old: str, new: str) -> None:
    global html
    assert html.count(old) == 1, f"marker not unique/found: {old[:70]!r}"
    html = html.replace(old, new)


def replace_block(start: str, end: str, new: str) -> None:
    """Replace everything from `start` up to (not including) `end`."""
    global html
    assert html.count(start) == 1 and html.count(end) == 1, (start, end)
    a, b = html.index(start), html.index(end)
    assert a < b
    html = html[:a] + new + html[b:]


replace_once("<title>Health Companion — رفيق الصحة</title>", "<title>Health Companion — recorded demo · رفيق الصحة</title>")
replace_once("</style>", css + "</style>")
replace_once('<select id="patient" aria-label="Patient">', '<select id="patient" aria-label="Patient" disabled>')
replace_once('<option value="PAT-03">Patient PAT-03</option>', '<option value="PAT-03">Omar · no history (AR)</option>')
replace_once('          <option value="">No patient selected</option>\n', "")
replace_once('      <div class="composer">\n        <form id="form">',
             '      <div class="composer">\n        <div class="scenarios" id="scenarios"></div>\n        <form id="form">')

# chips + status + send are replaced by the replay engine
replace_block("function renderChips() {", "// ---------- messages ----------", "")
replace_block("// ---------- send + stream ----------", "function finish()", js + "\n")

replace_once('setLang("en");\nrefreshStatus();\nsetInterval(refreshStatus, 20000);',
             'setLang(new URLSearchParams(location.search).get("lang") === "ar" ? "ar" : "en");')

DST.write_text(html, encoding="utf-8", newline="\n")
print("wrote", DST, len(html), "bytes")
