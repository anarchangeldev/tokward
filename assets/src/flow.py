import pathlib
OUT = pathlib.Path(__file__).resolve().parent.parent
T = {
 "dark":  dict(bg="#0d1017", card="#1b2030", fg="#f3ecff", dim="#8a8fa3", accent="#b68cff", line="#3a4160", pill="#161a26"),
 "light": dict(bg="#fff6e3", card="#ffffff", fg="#0d1017", dim="#6b6656", accent="#6f3fd1", line="#d9c9a3", pill="#fffbf2"),
}
L = {
 "en": dict(title="tok", sub="sealed with age", rows=[("git","credential helper"),("your shell","env.zsh"),("any command","tok run · one process"),("AI agent","uses it, never sees it"),("config files","tracked · rotated")]),
 "cz": dict(title="tok", sub="zapečetěno přes age", rows=[("git","credential helper"),("váš shell","env.zsh"),("jakýkoli příkaz","tok run · jen jeden proces"),("AI agent","použije, ale neuvidí"),("konfiguráky","hlídané · rotované")]),
}
MONO = "ui-monospace, 'SF Mono', SFMono-Regular, Menlo, Consolas, monospace"
SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"
def svg(t, l):
    H = 340; cy = H / 2
    rows = l["rows"]; n = len(rows); top = 30; step = (H - 2 * top) / (n - 1)
    parts = []
    for i, (name, how) in enumerate(rows):
        y = top + i * step
        parts.append(f'<path d="M420 {cy} C 560 {cy}, 600 {y}, 740 {y}" fill="none" stroke="{t["line"]}" stroke-width="2"/>'
                     f'<circle cx="740" cy="{y}" r="4.5" fill="{t["accent"]}"/>'
                     f'<rect x="756" y="{y-22}" width="444" height="44" rx="22" fill="{t["pill"]}" stroke="{t["line"]}" stroke-width="1.5"/>'
                     f'<text x="780" y="{y+6}" font-family="{SANS}" font-size="18" font-weight="700" fill="{t["fg"]}">{name}</text>'
                     f'<text x="1180" y="{y+6}" text-anchor="end" font-family="{MONO}" font-size="15" fill="{t["dim"]}">{how}</text>')
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="{H}" viewBox="0 0 1280 {H}" role="img" aria-label="{l['title']}: {', '.join(r[0] for r in rows)}">
  <rect width="1280" height="{H}" rx="24" fill="{t['bg']}"/>
  {''.join(parts)}
  <rect x="80" y="{cy-80}" width="340" height="160" rx="22" fill="{t['card']}" stroke="{t['accent']}" stroke-width="2.5"/>
  <g transform="translate(112,{cy-34}) scale(0.65)" stroke="{t['accent']}" fill="none" stroke-linecap="round" stroke-linejoin="round">
    <rect width="104" height="104" rx="22" stroke-width="6"/>
    <line x1="-4" y1="26" x2="-4" y2="38" stroke-width="7"/><line x1="-4" y1="66" x2="-4" y2="78" stroke-width="7"/>
    <circle cx="56" cy="52" r="27" stroke-width="5"/><circle cx="56" cy="52" r="7" fill="{t['accent']}" stroke-width="0"/>
    <g stroke-width="5"><line x1="56" y1="52" x2="56" y2="31"/><line x1="56" y1="52" x2="74.2" y2="62.5"/><line x1="56" y1="52" x2="37.8" y2="62.5"/></g>
  </g>
  <text x="208" y="{cy+4}" font-family="{MONO}" font-size="44" font-weight="800" fill="{t['fg']}">{l['title']}</text>
  <text x="208" y="{cy+34}" font-family="{MONO}" font-size="15" fill="{t['dim']}">{l['sub']}</text>
</svg>
'''
for th, t in T.items():
    for lg, l in L.items():
        (OUT / f"flow-{lg}-{th}.svg").write_text(svg(t, l))
print("ok")
