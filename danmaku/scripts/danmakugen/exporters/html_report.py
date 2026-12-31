"""Self-contained HTML report: live preview (video player with a danmaku
layer / comic pager / novel reader with 段评), screenshot wall, density curve,
per-segment timeline with frames and every danmaku."""

from __future__ import annotations

import html
import json
import os
import re
import textwrap
from pathlib import Path

from .. import personas
from ..lang import Lang, get_lang
from ..util import fmt_time


def _rel(target: str | Path, base: Path) -> str:
    target = Path(target)
    try:
        return Path(os.path.relpath(target, base)).as_posix()
    except ValueError:  # different drive on Windows
        return target.resolve().as_uri()


def _row(r: dict, lang: Lang) -> dict:
    u = r.get("user") or {}
    real = r.get("source") == "existing"
    pid = r.get("persona")
    try:
        persona = personas.get(pid, lang)["name"] if pid else (lang.t("h_real") if real else "-")
    except KeyError:
        persona = str(pid)
    intent = r.get("intent") or ""
    return {"id": r["id"], "t": r["t"], "text": r["text"], "mode": r.get("mode", 1), "size": r.get("size", 25),
            "color": f"#{int(r.get('color', 0xFFFFFF)) & 0xFFFFFF:06X}", "user": u.get("name") or u.get("mid_hash") or "",
            "lv": u.get("level"), "vip": u.get("vip", False), "persona": persona, "intent": intent,
            "intentLabel": lang.intents.get(intent, intent or (lang.t("h_real") if real else "-")), "src": r.get("source", ""),
            "meme": r.get("meme"), "likes": r.get("likes", 0), "seg": r.get("seg")}


def write_report(work: Path, manifest: dict, scenes: dict, records: list[dict], out: Path, shots: list[dict] | None = None,
                 wall: str | None = None, gif: str | None = None, stats: dict | None = None, lang: str | Lang = "zh") -> Path:
    lang = get_lang(lang)
    tr = lang.t
    kind, unit = manifest["kind"], manifest["unit"]
    meta = scenes.get("meta", {})
    segs = scenes.get("segments", [])
    data = {
        "kind": kind, "unit": unit, "title": meta.get("title") or manifest.get("title"),
        "danmaku": [_row(r, lang) for r in records],
        "segments": [{"id": s["id"], "start": s["start"], "end": s["end"], "summary": s["summary"], "mood": s["mood"],
                      "beats": s["beats"], "characters": s.get("characters", [])} for s in segs],
        "span": manifest["span"],
    }
    if kind == "video":
        data["video"] = _rel(manifest["source"], out.parent)
        data["duration"] = manifest["duration"]
        data["posterT"] = round((shots or [{"t": min(5.0, manifest["duration"] / 3)}])[0]["t"], 2)
        data["frames"] = [{"t": f["t"], "file": f["file"]} for f in manifest["frames"] if not f.get("dup_of")]
    elif kind == "text":
        tdoc = json.loads((work / "text.json").read_text(encoding="utf-8"))
        data["paragraphs"] = [{"idx": p["idx"], "text": p["text"]} for p in tdoc["paragraphs"]]
        data["chapters"] = tdoc["chapters"]
    else:
        data["pages"] = manifest["pages"]
    data["shots"] = shots or []
    st = stats or {}
    cards = [
        (tr("h_c_count"), len(records)),
        (tr("h_c_users"), st["users"] if "users" in st else len({(r.get("user") or {}).get("uid") for r in records})),
        (tr("h_c_len"), st.get("avgLen", "-")),
        (tr("h_c_memes"), st.get("memes", sum(1 for r in records if r.get("meme")))),
    ]
    if kind == "video":
        cards.insert(1, (tr("h_c_duration"), fmt_time(manifest["duration"])))
        per_min = len(records) / max(1e-6, manifest["duration"] / 60)
        cards.append((tr("h_c_rate"), f"{per_min:.0f}"))
    elif kind == "text":
        cards.insert(1, (tr("h_c_paras"), manifest["span"][1]))
    else:
        cards.insert(1, (tr("h_c_pages"), manifest["span"][1]))
    cards_html = "".join(f'<div class="card"><div class="v">{html.escape(str(v))}</div><div class="k">{html.escape(k)}</div></div>' for k, v in cards)
    media_html = ""
    if wall and not shots:  # the grid below already shows every shot
        media_html += f'<img class="wall" src="{html.escape(wall)}" alt="{tr("h_wall")}">'
    if gif:
        media_html += f'<img class="gif" src="{html.escape(gif)}" alt="{tr("h_gif")}">'
    sub = tr("h_kind_" + kind)
    page = re.sub(r"\{\{(\w+)\}\}", lambda m: _latin(lang)[m[1]] if m[1].startswith("latin") else tr(m[1]), TEMPLATE)
    page = page.replace("__TITLE__", html.escape(str(data["title"] or "")))
    synopsis = meta.get("synopsis", "")
    synopsis = textwrap.shorten(synopsis, 260, placeholder=" …") if lang.words else synopsis[:120]
    page = page.replace("__SUB__", html.escape(f"{sub} · {meta.get('genre', '')} · {synopsis}"))
    page = page.replace("__CARDS__", cards_html)
    page = page.replace("__MEDIA__", media_html)
    page = page.replace("__DATA__", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
    out.write_text(page, encoding="utf-8")
    return out


def _latin(lang: Lang) -> dict[str, str]:
    """The widths of Lang.char_width for the page's own layout."""
    if not lang.latin:
        return {"latin_table": "", "latin": "0.56"}
    return {"latin_table": "const LATIN = " + json.dumps(lang.latin) + ";\n", "latin": "(LATIN[ch] || 0.56)"}


TEMPLATE = r"""<!DOCTYPE html>
<html lang="{{h_lang}}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__ · {{h_title}}</title>
<style>
:root{--bg:#0f1115;--panel:#171a21;--line:#262b36;--text:#e8eaf0;--muted:#8b93a7;--accent:#ff6699;--accent2:#5ac8fa}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.6 -apple-system,{{h_fonts}},sans-serif}
a{color:var(--accent2)}header{padding:28px 32px 8px}h1{margin:0;font-size:26px}h2{font-size:18px;margin:0 0 14px}
.sub{color:var(--muted);margin-top:4px}.cards{display:flex;gap:12px;flex-wrap:wrap;margin:18px 0 4px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:12px 18px;min-width:110px}
.card .v{font-size:22px;font-weight:700}.card .k{color:var(--muted);font-size:12px}
section{margin:18px 32px;background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:20px}
.player{position:relative;background:#000;border-radius:10px;overflow:hidden;max-width:1100px}
.player video,.player img.page{display:block;width:100%}
.dm-layer{position:absolute;inset:0;pointer-events:none;overflow:hidden}
.dm{position:absolute;white-space:pre;font-weight:700;text-shadow:1px 0 1px #000,-1px 0 1px #000,0 1px 1px #000,0 -1px 1px #000;will-change:transform;left:0;top:0}
.dm.dk{text-shadow:1px 0 1px #fff,-1px 0 1px #fff,0 1px 1px #fff,0 -1px 1px #fff}
.ctrl{display:flex;gap:14px;align-items:center;margin:12px 0;color:var(--muted);flex-wrap:wrap}
.ctrl button{background:var(--line);color:var(--text);border:0;border-radius:8px;padding:6px 12px;cursor:pointer}
.ctrl button.on{background:var(--accent)}
.wall{width:100%;border-radius:10px;margin-bottom:12px}.gif{max-width:640px;width:100%;border-radius:10px}
.shots{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:12px}
.shots figure{margin:0;background:#000;border-radius:10px;overflow:hidden}.shots img{width:100%;display:block}
.shots figcaption{padding:6px 10px;color:var(--muted);font-size:12px}
svg text{fill:var(--muted);font-size:11px}
.seg{border-top:1px solid var(--line);padding:14px 0}.seg:first-child{border-top:0}
.seg-h{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}.tag{font-size:12px;padding:1px 8px;border-radius:999px;background:var(--line);color:var(--muted)}
.mood{background:#2a2140;color:#c9b6ff}.thumbs{display:flex;gap:6px;overflow-x:auto;margin:8px 0}.thumbs img{height:72px;border-radius:6px}
table{width:100%;border-collapse:collapse;font-size:13px}td,th{padding:5px 8px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
th{color:var(--muted);font-weight:500}.t{color:var(--accent2);white-space:nowrap;font-variant-numeric:tabular-nums}.u{color:var(--muted);white-space:nowrap}
.lv{display:inline-block;font-size:10px;padding:0 4px;border-radius:3px;background:#3a2a12;color:#ffb547;margin-left:4px}
.src{font-size:11px;color:var(--muted)}.memetag{font-size:11px;color:#ffd166}
.filters{display:flex;gap:10px;margin-bottom:10px;flex-wrap:wrap}.filters input,.filters select{background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:8px;padding:6px 10px}
.bars .row{display:flex;align-items:center;gap:8px;margin:3px 0}.bars .lab{width:110px;color:var(--muted);font-size:12px}.bars .bar{height:10px;background:var(--accent);border-radius:5px}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:24px}@media(max-width:900px){.grid2{grid-template-columns:1fr}}
.reader{max-width:760px;background:#f6f1e7;color:#2b2b2b;border-radius:12px;padding:24px 34px;font-size:17px;line-height:2}
.reader p{margin:0 0 10px;text-indent:2em;position:relative}.reader h3{color:#8a7a62;font-size:15px}
.badge{display:inline-block;margin-left:6px;font-size:12px;line-height:18px;padding:0 8px;border:1px solid #c9b08a;border-radius:10px;color:#a0784d;cursor:pointer;text-indent:0;background:#fbf7ee}
.cmts{background:#fff;border-radius:10px;margin:6px 0 14px;padding:8px 14px;text-indent:0;font-size:14px;line-height:1.6;box-shadow:0 2px 10px #0001}
.cmt{padding:6px 0;border-bottom:1px solid #eee}.cmt:last-child{border:0}.cmt .n{color:#999;font-size:12px}.cmt .lk{float:right;color:#aaa;font-size:12px}
footer{color:var(--muted);text-align:center;padding:24px;font-size:12px}
</style>
</head>
<body>
<header>
  <h1>__TITLE__</h1>
  <div class="sub">__SUB__</div>
  <div class="cards">__CARDS__</div>
</header>
<section id="preview"><h2>{{h_preview}}</h2><div id="previewBody"></div></section>
<section id="shotsSec"><h2>{{h_shots}}</h2>__MEDIA__<div class="shots" id="shots"></div></section>
<section><h2>{{h_density}}</h2><div id="density"></div></section>
<section class="grid2"><div><h2>{{h_intents}}</h2><div class="bars" id="intentBars"></div></div><div><h2>{{h_personas}}</h2><div class="bars" id="personaBars"></div></div></section>
<section><h2>{{h_detail}}</h2>
  <div class="filters"><input id="q" placeholder="{{h_search}}"><select id="fi"><option value="">{{h_all_intents}}</option></select><select id="fp"><option value="">{{h_all_personas}}</option></select></div>
  <div id="timeline"></div>
</section>
<footer>{{h_footer}}</footer>
<script>
const DATA = __DATA__;
const $ = s => document.querySelector(s);
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const fmt = t => { if (DATA.unit === 'para') return 'P' + Math.floor(t); if (DATA.unit === 'page') return '{{h_page_a}}' + Math.floor(t) + '{{h_page_b}}';
  t = Math.max(0, t); const h = Math.floor(t/3600), m = Math.floor(t%3600/60), s = Math.floor(t%60);
  return (h ? h + ':' + String(m).padStart(2,'0') : String(m).padStart(2,'0')) + ':' + String(s).padStart(2,'0'); };

/* ---------- danmaku engine (same lane rules as the Python layout) ---------- */
{{latin_table}}function textW(s, px){ let w = 0; for (const ch of s){ const c = ch.codePointAt(0); w += (c > 0x2e80 || c >= 0x1f000) ? 1 : {{latin}}; } return w * px + 4; }
function layoutDm(list, W, H, px, dur = 8, fixed = 4){
  const lh = px * 1.22, n = Math.max(1, Math.floor(H / lh)), nf = Math.max(1, Math.floor(H * 0.5 / lh));
  const last = new Array(n).fill(null), top = new Array(nf).fill(-1e9), bot = new Array(nf).fill(-1e9);
  const hist = Array.from({length: n}, () => []); let fx = [];
  // does a scroll comment (start s, width w, speed v) pass over [a, b] during [t0, t1]?
  const crosses = (s, w, v, a, b, t0, t1) => s + (W - b) / v < t1 && s + (W + w - a) / v > t0;
  return list.map(d => {
    const fpx = px * (d.size || 25) / 25, w = textW(d.text, fpx), t = d.tt;
    fx = fx.filter(f => f.e > t); for (let k = 0; k < n; k++) hist[k] = hist[k].filter(s => s.s + dur > t);
    if (d.mode === 4 || d.mode === 5){ const lanes = d.mode === 5 ? top : bot, a = (W - w) / 2, b = (W + w) / 2;
      const yOf = k => d.mode === 5 ? k * lh : H - (k + 1) * lh;
      const hits = y => hist.reduce((n, hs, k) => n + (Math.abs(k * lh - y) < lh * 0.9 ? hs.filter(s => crosses(s.s, s.w, s.v, a, b, t, t + fixed)).length : 0), 0);
      const free = lanes.map((u, k) => u <= t ? k : -1).filter(k => k >= 0);
      // like a player's 防遮挡: no clean lane, no comment
      const k = free.length ? free.reduce((best, k) => hits(yOf(k)) < hits(yOf(best)) ? k : best, free[0]) : -1;
      if (k < 0 || hits(yOf(k)) > 0) return null;
      lanes[k] = t + fixed; const y = yOf(k); fx.push({y, s: t, e: t + fixed, a, b});
      return {d, s: t, e: t + fixed, y, w, fpx, fixed: true}; }
    const v = (W + w) / dur; let pick = -1;
    for (let k = 0; k < n; k++){
      if (fx.some(f => Math.abs(f.y - k * lh) < lh * 0.9 && crosses(t, w, v, f.a, f.b, f.s, f.e))) continue;
      const L = last[k]; if (!L){ pick = k; break; }
      const ready = Math.max(L.s + (L.w + 18) / L.v, L.s + dur - W / v); if (ready <= t){ pick = k; break; } }
    if (pick < 0) return null; last[pick] = {s: t, w, v}; hist[pick].push({s: t, w, v});
    return {d, s: t, e: t + dur, y: pick * lh, w, fpx, v};
  }).filter(Boolean);
}
function isDark(c){ const m = /^#?([0-9a-f]{6})$/i.exec(c || ''); if (!m) return false; const n = parseInt(m[1], 16);
  return 0.299 * (n >> 16) + 0.587 * (n >> 8 & 255) + 0.114 * (n & 255) < 110; }
function makeStage(layer, list, getTime, opts){
  let placed = [], W = 0, H = 0, nodes = new Map(), enabled = true, opacity = 0.9, scale = 1;
  function relayout(){ W = layer.clientWidth; H = layer.clientHeight; const px = Math.max(14, H / 18 * scale);
    placed = layoutDm(list, W, H * (opts.area || 1), px); nodes.forEach(n => n.remove()); nodes.clear(); }
  function frame(){ const t = getTime(); const keep = new Set();
    if (enabled) for (const p of placed){ if (p.s > t) break; if (p.e < t) continue; keep.add(p);
      let el = nodes.get(p); if (!el){ el = document.createElement('div'); el.className = isDark(p.d.color) ? 'dm dk' : 'dm'; el.textContent = p.d.text;
        el.style.color = p.d.color; el.style.fontSize = p.fpx + 'px'; el.style.top = p.y + 'px'; layer.appendChild(el); nodes.set(p, el); }
      el.style.opacity = opacity; const x = p.fixed ? (W - p.w) / 2 : W - p.v * (t - p.s); el.style.transform = `translateX(${x}px)`; }
    nodes.forEach((el, p) => { if (!keep.has(p)){ el.remove(); nodes.delete(p); } });
    requestAnimationFrame(frame); }
  new ResizeObserver(relayout).observe(layer); relayout(); requestAnimationFrame(frame);
  return { toggle(){ enabled = !enabled; return enabled; }, setOpacity(v){ opacity = v; }, setScale(v){ scale = v; relayout(); }, relayout };
}
function controls(stage){
  const c = document.createElement('div'); c.className = 'ctrl';
  c.innerHTML = '<button class="on" id="tg">{{h_on}}</button><label>{{h_opacity}} <input id="op" type="range" min="0.2" max="1" step="0.05" value="0.9"></label><label>{{h_size}} <input id="sc" type="range" min="0.6" max="1.6" step="0.1" value="1"></label><span>{{h_total_a}}' + DATA.danmaku.length + '{{h_total_b}}</span>';
  c.querySelector('#tg').onclick = e => { const on = stage.toggle(); e.target.textContent = on ? '{{h_on}}' : '{{h_off}}'; e.target.classList.toggle('on', on); };
  c.querySelector('#op').oninput = e => stage.setOpacity(+e.target.value);
  c.querySelector('#sc').oninput = e => stage.setScale(+e.target.value);
  return c;
}

/* ---------- preview ---------- */
const body = $('#previewBody');
if (DATA.kind === 'video'){
  body.innerHTML = '<div class="player"><video id="v" controls preload="metadata" src="' + esc(DATA.video) + '#t=' + (DATA.posterT || 1) + '"></video><div class="dm-layer" id="layer"></div></div><div class="ctrl" style="font-size:12px">{{h_video_note}}</div>';
  const v = $('#v'); const list = DATA.danmaku.map(d => ({...d, tt: +d.t}));
  const stage = makeStage($('#layer'), list, () => v.currentTime, {area: 1}); body.appendChild(controls(stage));
} else if (DATA.kind === 'comic'){
  let page = 1; const P = DATA.pages.length;
  body.innerHTML = '<div class="ctrl"><button id="prev">{{h_prev}}</button><span id="pn"></span><button id="next">{{h_next}}</button></div><div class="player" style="max-width:760px"><img class="page" id="pg"><div class="dm-layer" id="layer"></div></div>';
  let t0 = performance.now(), stage = null; const layer = $('#layer');
  function show(){ $('#pg').src = DATA.pages[page - 1].file; const o = DATA.pages[page - 1].source_page; $('#pn').textContent = page + ' / ' + P + (o ? '{{h_origin_a}}' + o + '{{h_origin_b}}' : ''); t0 = performance.now(); layer.innerHTML = '';
    const list = DATA.danmaku.filter(d => Math.floor(d.t) === page).map(d => ({...d, tt: (d.t - page) * 10}));
    stage = makeStage(layer, list, () => ((performance.now() - t0) / 1000) % 18, {area: 0.85}); }
  $('#prev').onclick = () => { page = Math.max(1, page - 1); show(); }; $('#next').onclick = () => { page = Math.min(P, page + 1); show(); };
  $('#pg').onload = () => stage && stage.relayout(); show();
} else {
  const by = {}; DATA.danmaku.forEach(d => (by[d.t] = by[d.t] || []).push(d));
  const chapStart = {}; (DATA.chapters || []).forEach(c => chapStart[c.start] = c.title);
  let h = '<div class="reader">';
  for (const p of DATA.paragraphs){ if (chapStart[p.idx]) h += '<h3>' + esc(chapStart[p.idx]) + '</h3>';
    const n = (by[p.idx] || []).length; h += '<p>' + esc(p.text) + (n ? '<span class="badge" data-p="' + p.idx + '">' + n + '</span>' : '') + '</p><div class="cm" id="cm' + p.idx + '"></div>'; }
  body.innerHTML = h + '</div>';
  body.addEventListener('click', e => { const b = e.target.closest('.badge'); if (!b) return; const box = $('#cm' + b.dataset.p);
    if (box.innerHTML){ box.innerHTML = ''; return; }
    const list = (by[b.dataset.p] || []).slice().sort((a, b) => b.likes - a.likes);
    box.innerHTML = '<div class="cmts">' + list.map(d => '<div class="cmt"><span class="n">' + esc(d.user) + (d.lv == null ? '' : '<span class="lv">Lv' + d.lv + '</span>') + '</span><span class="lk">{{h_like}}' + (d.likes || '') + '</span><div>' + esc(d.text) + '</div></div>').join('') + '</div>'; });
}

/* ---------- shots ---------- */
const shotBox = $('#shots');
if (DATA.shots.length){ shotBox.innerHTML = DATA.shots.map(s => '<figure><img loading="lazy" src="shots/' + esc(s.file) + '"><figcaption>' + fmt(s.t) + ' · {{h_on_screen_a}}' + s.visible.length + '{{h_on_screen_b}}</figcaption></figure>').join(''); }
else if (!document.querySelector('.wall')) $('#shotsSec').style.display = 'none';

/* ---------- density ---------- */
(function(){
  const [a, b] = DATA.span; const span = Math.max(1, b - a + (DATA.unit === 's' ? 0 : 1));
  const nb = DATA.unit === 's' ? Math.min(240, Math.max(30, Math.round(span / 5))) : Math.min(240, span);
  const bins = new Array(nb).fill(0); const bw = span / nb;
  DATA.danmaku.forEach(d => { const i = Math.min(nb - 1, Math.floor((d.t - a) / bw)); if (i >= 0) bins[i]++; });
  const W = 1000, H = 160, mx = Math.max(1, ...bins); let path = 'M0,' + H;
  bins.forEach((v, i) => { path += ' L' + (i * W / nb).toFixed(1) + ',' + (H - v / mx * (H - 20)).toFixed(1) + ' L' + ((i + 1) * W / nb).toFixed(1) + ',' + (H - v / mx * (H - 20)).toFixed(1); });
  path += ' L' + W + ',' + H + ' Z';
  let marks = ''; DATA.segments.forEach(s => s.beats.forEach(bt => { const x = (bt.t - a) / span * W;
    marks += '<line x1="' + x + '" x2="' + x + '" y1="0" y2="' + H + '" stroke="#ffd166" stroke-opacity="' + (0.25 + 0.2 * bt.intensity) + '"><title>' + esc(fmt(bt.t) + ' ' + bt.type + ' ' + bt.note) + '</title></line>'; }));
  let ticks = ''; for (let i = 0; i <= 5; i++){ const x = i / 5 * W; ticks += '<text x="' + Math.min(W - 40, x) + '" y="' + (H + 14) + '">' + fmt(a + i / 5 * span) + '</text>'; }
  $('#density').innerHTML = '<svg viewBox="0 0 ' + W + ' ' + (H + 18) + '" width="100%"><path d="' + path + '" fill="#ff669955" stroke="#ff6699"/>' + marks + ticks + '</svg><div class="src">{{h_beats}}</div>';
})();

/* ---------- bars ---------- */
function bars(el, counts){ const tot = Object.values(counts).reduce((x, y) => x + y, 0) || 1; const mx = Math.max(...Object.values(counts), 1);
  el.innerHTML = Object.entries(counts).sort((x, y) => y[1] - x[1]).map(([k, v]) => '<div class="row"><span class="lab">' + esc(k) + '</span><span class="bar" style="width:' + (v / mx * 60) + '%"></span><span class="src">' + v + ' · ' + (v / tot * 100).toFixed(0) + '%</span></div>').join(''); }
const ci = {}, cp = {}; DATA.danmaku.forEach(d => { ci[d.intentLabel] = (ci[d.intentLabel] || 0) + 1; cp[d.persona] = (cp[d.persona] || 0) + 1; });
bars($('#intentBars'), ci); bars($('#personaBars'), cp);
Object.keys(ci).forEach(k => $('#fi').insertAdjacentHTML('beforeend', '<option>' + esc(k) + '</option>'));
Object.keys(cp).forEach(k => $('#fp').insertAdjacentHTML('beforeend', '<option>' + esc(k) + '</option>'));

/* ---------- timeline ---------- */
function renderTimeline(){
  const q = $('#q').value.trim().toLowerCase(), fi = $('#fi').value, fp = $('#fp').value;
  const bySeg = {}; DATA.danmaku.forEach(d => { if (fi && d.intentLabel !== fi) return; if (fp && d.persona !== fp) return;
    if (q && !(d.text.toLowerCase().includes(q) || d.user.toLowerCase().includes(q) || (d.meme || '').toLowerCase().includes(q))) return;
    (bySeg[d.seg] = bySeg[d.seg] || []).push(d); });
  let h = '';
  for (const s of DATA.segments){ const list = bySeg[s.id] || []; if ((q || fi || fp) && !list.length) continue;
    h += '<div class="seg"><div class="seg-h"><b>' + fmt(s.start) + ' – ' + fmt(s.end) + '</b><span class="tag mood">' + esc(s.mood) + '</span><span class="tag">' + list.length + '{{h_n}}</span><span>' + esc(s.summary) + '</span></div>';
    if (DATA.frames){ const fr = DATA.frames.filter(f => f.t >= s.start && f.t <= s.end); if (fr.length) h += '<div class="thumbs">' + fr.map(f => '<img loading="lazy" title="' + fmt(f.t) + '" src="' + esc(f.file) + '">').join('') + '</div>'; }
    if (list.length) h += '<table><tr><th>{{h_th_pos}}</th><th>{{h_th_user}}</th><th>{{h_th_role}}</th><th>{{h_th_text}}</th></tr>' + list.map(d => '<tr><td class="t">' + fmt(d.t) + '</td><td class="u">' + esc(d.user) + (d.lv == null ? '' : '<span class="lv">Lv' + d.lv + '</span>') + '</td><td class="src">' + esc(d.persona) + ' · ' + esc(d.intentLabel) + (d.src ? ' · ' + esc(d.src) : '') + '</td><td><span style="color:' + (d.color === '#FFFFFF' ? 'inherit' : d.color) + '">' + esc(d.text) + '</span>' + (d.meme ? ' <span class="memetag">#' + esc(d.meme) + '</span>' : '') + '</td></tr>').join('') + '</table>';
    h += '</div>'; }
  $('#timeline').innerHTML = h || '<div class="src">{{h_none}}</div>';
}
['#q', '#fi', '#fp'].forEach(s => $(s).addEventListener('input', renderTimeline)); renderTimeline();
</script>
</body>
</html>
"""
