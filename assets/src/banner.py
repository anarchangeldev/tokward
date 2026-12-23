import pathlib
OUT = pathlib.Path(__file__).resolve().parent.parent
THEMES = {
  "dark":  dict(bg="#0d1017", bg2="#161a26", fg="#f3ecff", dim="#8a8fa3", accent="#b68cff", ok="#5fe39a", warn="#ffb938", win="#1b2030", line="#2a3045", glow="0.55"),
  "light": dict(bg="#fff6e3", bg2="#f6ead0", fg="#0d1017", dim="#6b6656", accent="#6f3fd1", ok="#1f8a4c", warn="#a86500", win="#ffffff", line="#e6d9b8", glow="0.25"),
}
MONO = "ui-monospace, 'SF Mono', SFMono-Regular, Menlo, Consolas, monospace"
SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"
def svg(t):
    term = [
      ("$ ", "accent", "tok run github -- gh pr list", "fg"),
      ("  ", "dim", "# gh gets the token, you never see it", "dim"),
      ("", "", "", ""),
      ("$ ", "accent", "tok status", "fg"),
      ("  github_api   ", "fg", "ok", "ok"),
      ("    git-helper ", "dim", "✓  env-file ✓  run-ref ✓", "ok"),
      ("  vps_root     ", "fg", "expires in 9 days", "warn"),
    ]
    rows = []
    y = 166
    for a, ca, b, cb in term:
        if a or b:
            rows.append(f'<text x="742" y="{y}" font-family="{MONO}" font-size="17" xml:space="preserve">'
                        f'<tspan fill="{t[ca] if ca else t["fg"]}">{a}</tspan><tspan fill="{t[cb]}">{b}</tspan></text>')
        y += 25
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="400" viewBox="0 0 1280 400" role="img" aria-label="tokward: a vault for your tokens that knows where each one is used">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="{t['bg']}"/><stop offset="1" stop-color="{t['bg2']}"/>
    </linearGradient>
    <radialGradient id="glow" gradientUnits="userSpaceOnUse" cx="300" cy="190" r="560">
      <stop offset="0" stop-color="{t['accent']}" stop-opacity="{t['glow']}"/><stop offset="1" stop-color="{t['accent']}" stop-opacity="0"/>
    </radialGradient>
    <clipPath id="clip"><rect width="1280" height="400" rx="24"/></clipPath>
    <pattern id="dots" width="22" height="22" patternUnits="userSpaceOnUse">
      <circle cx="2" cy="2" r="1.2" fill="{t['line']}"/>
    </pattern>
  </defs>
  <g clip-path="url(#clip)">
    <rect width="1280" height="400" fill="url(#bg)"/>
    <rect width="1280" height="400" fill="url(#dots)" opacity="0.6"/>
    <rect width="1280" height="400" fill="url(#glow)"/>
  </g>

  <!-- vault glyph -->
  <g transform="translate(86,112)" stroke="{t['accent']}" fill="none" stroke-linecap="round" stroke-linejoin="round">
    <rect width="104" height="104" rx="22" stroke-width="6"/>
    <line x1="-4" y1="26" x2="-4" y2="38" stroke-width="7"/><line x1="-4" y1="66" x2="-4" y2="78" stroke-width="7"/>
    <circle cx="56" cy="52" r="27" stroke-width="5"/>
    <circle cx="56" cy="52" r="7" fill="{t['accent']}" stroke-width="0"/>
    <g stroke-width="5">
      <line x1="56" y1="52" x2="56" y2="31"/>
      <line x1="56" y1="52" x2="74.2" y2="62.5"/>
      <line x1="56" y1="52" x2="37.8" y2="62.5"/>
    </g>
  </g>
  <text x="214" y="196" font-family="{MONO}" font-size="78" font-weight="800" fill="{t['fg']}" letter-spacing="-2">tok<tspan fill="{t['accent']}">ward</tspan></text>
  <text x="88" y="276" font-family="{SANS}" font-size="27" font-weight="600" fill="{t['fg']}">A vault for your tokens that knows</text>
  <text x="88" y="312" font-family="{SANS}" font-size="27" font-weight="600" fill="{t['fg']}">where each one is used.</text>
  <text x="88" y="352" font-family="{SANS}" font-size="19" fill="{t['dim']}">AI agents use the token. They never see it.</text>

  <!-- terminal -->
  <g>
    <rect x="712" y="88" width="500" height="250" rx="14" fill="{t['win']}" stroke="{t['line']}" stroke-width="1.5"/>
    <circle cx="738" cy="114" r="6" fill="#ff5f57"/><circle cx="758" cy="114" r="6" fill="#febc2e"/><circle cx="778" cy="114" r="6" fill="#28c840"/>
    <text x="962" y="119" text-anchor="middle" font-family="{MONO}" font-size="13" fill="{t['dim']}">~ zsh</text>
    <line x1="712" y1="134" x2="1212" y2="134" stroke="{t['line']}" stroke-width="1.5"/>
    {"".join(rows)}
  </g>
</svg>
'''
for name, t in THEMES.items():
    (OUT / f"banner-{name}.svg").write_text(svg(t))
print("ok")
