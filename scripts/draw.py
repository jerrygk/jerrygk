"""Draw the three pictures in my profile README from my own commits.

Each commit I have authored in a repository I own becomes one ball on a Galton
board, sixteen steps of a random walk and one count in the picture of my week.
The bits of its hash decide where the ball and the steps go, which is why
nobody arranges the shapes.

Commits are listed through the GitHub API with LANG_TOKEN, a fine-grained
token with read-only Metadata and Contents access. The language of a commit is
the one with most changed lines among its code files, and notebooks and markup
count only when a commit changes nothing else. Each language is looked up once
and kept in data/langs.json under a hash of the commit id, which means that a
daily run asks only about new commits. Forks, archived repositories and any
repository named in the LANG_SKIP secret are left out.

What reaches the public files for each commit is the hash bits that place its
ball and its steps, its language, and its age to the nearest season.
Repository names, commit ids, messages and exact times are never written or
printed. Standard library only.

Language colours are from github-linguist/linguist (MIT License). See NOTICE.
"""

import cmath
import hashlib
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from collections import Counter, namedtuple
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

API = "https://api.github.com"
LOGIN = os.environ.get("GITHUB_REPOSITORY_OWNER", "jerrygk")
# Repositories to leave out, by name, comma separated. Kept in the LANG_SKIP
# secret so that private repository names never appear in this public file.
SKIP = {name.strip().lower() for name in os.environ.get("LANG_SKIP", "").split(",") if name.strip()}
ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data" / "langs.json"
LIMIT = 4000  # new commits looked up in one run, to stay inside the hourly API allowance
SHOWN = 6  # languages named before the rest are grouped as Other
REPLAYED = 300  # balls that fall in the Galton replay, the newest ones

EXT = {
    "py": "Python", "rs": "Rust", "ts": "TypeScript", "tsx": "TypeScript", "js": "JavaScript", "jsx": "JavaScript",
    "mjs": "JavaScript", "lean": "Lean", "cu": "Cuda", "cuh": "Cuda", "cpp": "C++", "cc": "C++", "hpp": "C++",
    "c": "C", "h": "C", "sh": "Shell", "zsh": "Shell", "bash": "Shell", "jl": "Julia", "r": "R", "m": "MATLAB",
    "f90": "Fortran", "ml": "OCaml", "sql": "SQL", "swift": "Swift", "go": "Go", "java": "Java", "kt": "Kotlin",
    "astro": "Astro", "tex": "TeX", "ipynb": "Jupyter Notebook", "html": "HTML", "css": "CSS", "scss": "SCSS",
}
QUIET = {"TeX", "Jupyter Notebook", "HTML", "CSS", "SCSS"}  # counted only when a commit changes no code
# Official colours from github-linguist/linguist languages.yml
COLOURS = {
    "Astro": "#ff5a03", "C": "#555555", "C++": "#f34b7d", "CSS": "#663399", "Cuda": "#3A4E3A", "Fortran": "#4d41b1",
    "Go": "#00ADD8", "HTML": "#e34c26", "Java": "#b07219", "JavaScript": "#f1e05a", "Julia": "#a270ba",
    "Jupyter Notebook": "#DA5B0B", "Kotlin": "#A97BFF", "Lean": "#3d6ac9", "MATLAB": "#e16737", "OCaml": "#ef7a08",
    "Python": "#3572A5", "R": "#198CE7", "Rust": "#dea584", "SCSS": "#c6538c", "SQL": "#e38c00", "Shell": "#89e051",
    "Swift": "#F05138", "TeX": "#3D6117", "TypeScript": "#3178c6",
}
OTHER = "#8b949e"
SHORT = {"Jupyter Notebook": "Jupyter"}
VARS = {
    "light": "--bg:#fff;--fg:#1f2328;--mu:#59636e;--bd:#d1d9e0;--hot:#e8590c",
    "dark": "--bg:#0d1117;--fg:#f0f6fc;--mu:#9198a1;--bd:#3d444d;--hot:#ff9d4d",
}
SANS = "-apple-system,BlinkMacSystemFont,'Segoe UI','Noto Sans',Helvetica,Arial,sans-serif"
MONO = "ui-monospace,SFMono-Regular,'SF Mono',Menlo,Consolas,monospace"
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
Commit = namedtuple("Commit", "when bits steps lang")


# ---------- data ----------

def get(url, token):
    request = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json", "User-Agent": "profile-pictures",
        "Authorization": f"Bearer {token}", "X-GitHub-Api-Version": "2022-11-28"})
    for attempt in (0, 1):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.loads(response.read()), response.headers.get("Link") or ""
        except urllib.error.HTTPError:
            raise
        except urllib.error.URLError:
            if attempt:
                raise
            time.sleep(2)


def pages(url, token):
    while url:
        page, link = get(url, token)
        yield from page
        url = next((part.split(";")[0].strip(" <>") for part in link.split(",") if 'rel="next"' in part), None)


def history(token):
    """Every commit I authored in my own repositories, oldest first, as (time, id, repository)."""
    seen = {}
    for repo in pages(f"{API}/user/repos?affiliation=owner&visibility=all&per_page=100", token):
        if repo["fork"] or repo["archived"] or repo["name"].lower() in SKIP:
            continue
        try:
            for item in pages(f"{API}/repos/{repo['full_name']}/commits?author={LOGIN}&per_page=100", token):
                when = datetime.fromisoformat(item["commit"]["author"]["date"].replace("Z", "+00:00"))
                seen.setdefault(item["sha"], (when, repo["full_name"]))
        except urllib.error.HTTPError as error:
            if error.code not in (404, 409):  # 409 is an empty repository
                raise
    return sorted((when, sha, full) for sha, (when, full) in seen.items())


def changed(full, sha, token):
    """The language with most changed lines in one commit."""
    lines = Counter()
    for file in get(f"{API}/repos/{full}/commits/{sha}", token)[0].get("files", []):
        name = file["filename"].rsplit("/", 1)[-1]
        language = EXT.get(name.rsplit(".", 1)[-1].lower()) if "." in name else None
        if language:
            lines[language] += file["additions"] + file["deletions"]
    code = {name: count for name, count in lines.items() if name not in QUIET}
    pick = code or lines
    return max(pick, key=pick.get) if pick else "Other"


def languages(found, token):
    """One language per commit. Only commits that are not in the cache cost a request."""
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    key = lambda sha: hashlib.sha256(sha.encode()).hexdigest()[:12]

    def look(item):
        try:
            time.sleep(0.1)
            return key(item[1]), changed(item[2], item[1], token)
        except Exception:  # asked again on the next run
            return None

    new = [item for item in found if key(item[1]) not in cache][:LIMIT]
    with ThreadPoolExecutor(3) as pool:
        for result in pool.map(look, new):
            if result:
                cache[result[0]] = result[1]
    keep = {key(sha) for _, sha, _ in found}
    cache = {k: v for k, v in cache.items() if k in keep}
    CACHE.parent.mkdir(exist_ok=True)
    CACHE.write_text(json.dumps(cache, indent=0, sort_keys=True) + "\n")
    return [cache.get(key(sha), "Other") for _, sha, _ in found]


# ---------- drawing ----------

def n(value):
    return f"{value:.1f}".rstrip("0").rstrip(".")


def it(text):
    return f'<tspan class="i">{text}</tspan>'


def vec(text):
    return f'<tspan font-weight="700">{text}</tspan>'


def sub(text):
    return f'<tspan dy="3.5" font-size="72%">{text}</tspan><tspan dy="-3.5" font-size="1">\u200b</tspan>'


def sup(text):
    return f'<tspan dy="-5.5" font-size="72%">{text}</tspan><tspan dy="5.5" font-size="1">\u200b</tspan>'


def minus(value):
    return str(value).replace("-", "\u2212")


def win(a, b, dur):
    """Animation for a text that shows only between the fractions a and b of a loop."""
    if a <= 0:
        times, values = f"0;{b:.4f};1", "1;0;0"
    elif b >= 1:
        times, values = f"0;{a:.4f};1", "0;1;1"
    else:
        times, values = f"0;{a:.4f};{b:.4f};1", "0;1;0;0"
    return (f'<animate attributeName="opacity" calcMode="discrete" dur="{dur}s" repeatCount="indefinite" '
            f'keyTimes="{times}" values="{values}"/>')


def frame(width, height, label, theme, body, extra=""):
    """One SVG file. A theme of auto follows the reader and brings its own background, for the replays."""
    root = (f":root{{{VARS['light']}}}@media (prefers-color-scheme:dark){{:root{{{VARS['dark']}}}}}" if theme == "auto"
            else f":root{{{VARS[theme]}}}")
    style = (f"<style>{root}text{{font-family:{SANS};fill:var(--fg)}}.m{{fill:var(--mu)}}.n{{font-family:{MONO}}}"
             ".i{font-style:italic}.fg{fill:var(--fg)}.hot{fill:var(--hot)}.bgf{fill:var(--bg)}.pm{fill:var(--mu)}"
             ".sf{stroke:var(--fg)}.sm{stroke:var(--mu)}.sb{stroke:var(--bd)}.sh{stroke:var(--hot)}.still{display:none}"
             f"@media (prefers-reduced-motion:reduce){{.anim{{display:none}}.still{{display:inline}}}}{extra}</style>")
    back = f'<rect class="bgf" width="{width}" height="{height}"/>' if theme == "auto" else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
            f'role="img" aria-label="{label}">{style}{back}{body}</svg>\n')


def palette(commits):
    """Language to (name shown, colour, commits), with the small ones grouped as Other."""
    counts = Counter(commit.lang for commit in commits)
    named = [name for name, _ in counts.most_common() if name in COLOURS][:SHOWN]
    rest = sum(count for name, count in counts.items() if name not in named)
    look = {name: (SHORT.get(name, name), COLOURS[name]) for name in named}
    rows = [(SHORT.get(name, name), COLOURS[name], counts[name]) for name in named]
    if rest:
        rows.append(("Other", OTHER, rest))
    return (lambda name: look.get(name, ("Other", OTHER))), sorted(rows, key=lambda row: -row[2])


def dots(points, width):
    """Many round dots as a few paths, one for each colour, which is far smaller than one element each."""
    by = {}
    for x, y, colour in points:
        by.setdefault(colour, []).append(f"M{n(x)} {n(y)}h.01")
    return "".join(f'<path stroke="{colour}" stroke-width="{n(width)}" stroke-linecap="round" d="{"".join(d)}"/>'
                   for colour, d in by.items())


def galton(commits, look, rows, theme, replay=False):
    total, cx, dx, y0, dy = len(commits), 310, 44, 16, 14
    ks = [bin(commit.bits).count("1") for commit in commits]
    tall = max(ks.count(k) for k in range(13))
    for pitch in (6.6, 5.5, 4.4, 3.6, 3, 2.5, 2, 1.6):  # the balls shrink as the pile grows
        per = int(40 // pitch)
        layers = math.ceil(tall / per)
        if layers * pitch <= 215:
            break
    r, floor = pitch * 0.455, round(194 + max(layers * pitch, 60) + 46)
    s = ('<path class="sm" stroke-width="3.2" stroke-linecap="round" d="'
         + "".join(f"M{n(cx + (i - j / 2) * dx)} {y0 + j * dy + 8}h.01" for j in range(12) for i in range(j + 1)) + '"/>')
    s += ('<path class="sb" d="' + "".join(f"M{cx + (k - 6.5) * dx} {y0 + 12 * dy + 10}V{floor}" for k in range(14))
          + f'"/><path class="sf" stroke-width="1.2" d="M{cx - 6.5 * dx} {floor}H{cx + 6.5 * dx}"/>')
    seen, rest, falling = [0] * 13, [], ""
    for i, commit in enumerate(commits):
        k, m = ks[i], seen[ks[i]]
        seen[k] += 1
        x = cx + (k - 6) * dx - (per - 1) * pitch / 2 + (m % per) * pitch
        y = floor - r - (m // per) * pitch
        colour = look(commit.lang)[1]
        path = (f"M{cx} {y0 - 6}" + "".join(f"l{22 if commit.bits >> j & 1 else -22} {21 if j == 0 else 14}" for j in range(12))
                + f"L{n(x)} {n(y)}")
        if replay and i >= total - REPLAYED:  # the newest balls fall one after another, once
            begin = n(0.4 + 10 * (i - max(0, total - REPLAYED)) / min(total, REPLAYED))
            falling += (f'<circle r="{n(r)}" fill="{colour}" visibility="hidden"><set attributeName="visibility" to="visible" '
                        f'begin="{begin}s" fill="freeze"/><animateMotion begin="{begin}s" dur="0.9s" fill="freeze" path="{path}"/></circle>')
            continue
        rest.append((x, y, colour))
        if i == total - 1:  # the newest ball keeps falling, its bits appear peg by peg and k counts them
            bits = [commit.bits >> j & 1 for j in range(12)]
            seg = [math.hypot(22, 21)] + [math.hypot(22, 14)] * 11
            seg.append(math.hypot(x - cx - sum(22 if bit else -22 for bit in bits), y - (y0 + 11 * dy + 8 + dy / 2)))
            when = [0.8 * sum(seg[:j + 1]) / sum(seg) for j in range(12)]
            edge = [0] + when + [1]
            falling = (
                f'<g class="anim"><circle r="{n(r + .6)}" fill="{colour}" class="sf"><animateMotion dur="3.2s" repeatCount="indefinite" '
                f'path="{path}" keyPoints="0;1;1" keyTimes="0;.8;1" calcMode="linear"/></circle>'
                + "".join(f'<text class="n" x="{n(24 + 7.5 * j)}" y="99" font-size="12" opacity="0">{bit}{win(when[j], 1, 3.2)}</text>'
                          for j, bit in enumerate(bits))
                + "".join(f'<text class="n" x="74" y="118" font-size="12.5" font-weight="600" opacity="0">{sum(bits[:q])}'
                          f'{win(edge[q], edge[q + 1], 3.2)}</text>' for q in range(13))
                + f'</g><g class="still"><text class="n" x="24" y="99" font-size="12" letter-spacing="0.3">{"".join(map(str, bits))}</text>'
                f'<text class="n" x="74" y="118" font-size="12.5" font-weight="600">{sum(bits)}</text></g>'
                f'<text x="0" y="99" font-size="12.5">{it("b")} =</text>'
                f'<text x="0" y="118" font-size="12.5">{it("k")} = Σ{sub(it("i"))}{it("b")}{sub(it("i"))} =</text>')
    s += dots(rest, 2 * r) + falling
    comb = [math.comb(12, k) for k in range(13)]
    s += ('<polyline class="sf" fill="none" stroke-width="1.2" stroke-dasharray="3 3" points="'
          + " ".join(f"{cx + (k - 6) * dx},{n(floor - total * comb[k] / 4096 / per * pitch)}" for k in range(13)) + '"/>'
          f'<text class="m" x="{n(cx + 2.1 * dx)}" y="{n(floor - total * 495 / 4096 / per * pitch - 22)}" font-size="11">what chance predicts</text>')
    for k, text in ((-6, "12 lefts"), (0, "6 and 6"), (6, "12 rights")):
        s += f'<text class="m n" x="{cx + k * dx}" y="{floor + 14}" text-anchor="middle" font-size="10.5">{text}</text>'
    mean = sum(ks) / total
    spread = math.sqrt(sum((k - mean) ** 2 for k in ks) / total)
    s += (f'<text x="0" y="17" font-size="17" font-weight="600">{total:,} commits</text>'
          '<text class="m" x="52" y="39" font-size="10.5">measured</text><text class="m" x="122" y="39" font-size="10.5">theory</text>'
          f'<text x="0" y="57" font-size="13">⟨{it("k")}⟩</text><text class="n" x="52" y="57" font-size="12.5" font-weight="600">{mean:.2f}</text>'
          '<text class="n m" x="122" y="57" font-size="12.5">6</text>'
          f'<text x="0" y="75" font-size="13">{it("σ")}</text><text class="n" x="52" y="75" font-size="12.5" font-weight="600">{spread:.2f}</text>'
          '<text class="n m" x="122" y="75" font-size="12.5">√3 ≈ 1.73</text>'
          f'<text class="m" x="{cx}" y="{floor + 39}" text-anchor="middle" font-size="13">{it("P")}({it("k")}) = {it("C")}(12, {it("k")}) / 2{sup("12")}</text>')
    for j, (name, colour, count) in enumerate(rows):
        s += (f'<circle cx="470" cy="{11 + j * 15}" r="4" fill="{colour}"/><text class="m" x="480" y="{15 + j * 15}" font-size="11.5">{name}</text>'
              f'<text x="620" y="{15 + j * 15}" text-anchor="end" font-size="11.5" font-weight="600">{round(100 * count / total)} %</text>')
    label = (f"A Galton board. {total} commits have fallen through twelve rows of pegs into thirteen bins and form a bell shape. "
             "A dashed line shows what chance predicts.")
    return frame(620, floor + 50, label, theme, s, "path{fill:none}")


def walk(commits, look, theme, replay=False):
    total, pts, ends = len(commits), [(0, 0)], [0]
    for commit in commits:
        for byte in commit.steps:
            (x, y), d = pts[-1], byte & 3
            pts.append((x + (d == 0) - (d == 1), y + (d == 2) - (d == 3)))
        ends.append(len(pts) - 1)
    steps = len(pts) - 1
    # the frame moves in steps of eight cells, which keeps the picture still on most days
    x0, x1 = math.floor((min(p[0] for p in pts) - 1) / 8) * 8, math.ceil((max(p[0] for p in pts) + 1) / 8) * 8
    y0, y1 = math.floor((min(p[1] for p in pts) - 1) / 8) * 8, math.ceil((max(p[1] for p in pts) + 1) / 8) * 8
    scale = min(560 / (x1 - x0), 320 / (y1 - y0))
    tx, ty = 20 + (560 - (x1 - x0) * scale) / 2 - x0 * scale, 14 + (320 - (y1 - y0) * scale) / 2 - y0 * scale
    place = f'transform="translate({n(tx)} {n(ty)}) scale({scale:.3f})"'
    X, Y = (lambda p: n(tx + p[0] * scale)), (lambda p: n(ty + p[1] * scale))

    def moves(a, b):  # the steps from point a to point b, with repeats joined
        out, last, run = [], None, 0
        for (ax, ay), (bx, by) in zip(pts[a:b], pts[a + 1:b + 1]):
            step = ("h", bx - ax) if bx != ax else ("v", by - ay)
            if step == last:
                run += 1
                continue
            if last:
                out.append(f"{last[0]}{last[1] * run}")
            last, run = step, 1
        if last:
            out.append(f"{last[0]}{last[1] * run}")
        return "".join(out)

    def fade(commit):  # older strokes are fainter, in four steps of age
        days = (commits[-1].when - commit.when).days
        return "" if days < 30 else ' stroke-opacity=".8"' if days < 180 else ' stroke-opacity=".62"' if days < 365 else ' stroke-opacity=".45"'

    old, key, start = "", None, 0
    for i in range(total):  # neighbouring commits of one colour and age share a path
        this = (look(commits[i].lang)[1], fade(commits[i])) if i < total - 1 else None
        if this != key:
            if key:
                old += f'<path stroke="{key[0]}"{key[1]} d="M{pts[start][0]},{pts[start][1]}{moves(start, ends[i])}"/>'
            key, start = this, ends[i]
    body = f'<g class="w" {place} stroke-linejoin="round" stroke-linecap="round">{old}</g>'
    last = "M" + "L".join(f"{X(p)} {Y(p)}" for p in pts[ends[total - 1]:])
    attrs = (f'd="{last}" pathLength="1" stroke="{look(commits[-1].lang)[1]}" stroke-width="2.8" '
             'stroke-linejoin="round" stroke-linecap="round"')
    hot = f"<path {attrs}/>"
    ring = f'<circle class="sf" cx="{X(pts[0])}" cy="{Y(pts[0])}" r="6" fill="none" stroke-width="1.5"/>'
    dot = (f'<circle class="fg" cx="{X(pts[-1])}" cy="{Y(pts[-1])}" r="4.5"/><g class="anim"><circle class="sf" cx="{X(pts[-1])}" '
           f'cy="{Y(pts[-1])}" r="4.5" fill="none" stroke-width="1.5"><animate attributeName="r" values="4.5;13" dur="2.4s" '
           'repeatCount="indefinite"/><animate attributeName="opacity" values=".9;0" dur="2.4s" repeatCount="indefinite"/></circle></g>')
    num = lambda value: f'<tspan class="n" font-weight="600">{value}</tspan>'

    def row(q):  # the numbers after q of the newest sixteen steps
        px, py = pts[ends[total - 1] + q]
        return (f'{it("N")} = {num(f"{steps - 16 + q:,}")} steps<tspan dx="18">{vec("r")}{sub(it("N"))} = </tspan>'
                f'{num(f"({minus(px)}, {minus(-py)})")}<tspan dx="18">|{vec("r")}{sub(it("N"))}| = </tspan>{num(f"{math.hypot(px, py):.0f}")}')

    back = sum(1 for p in pts[1:] if p == (0, 0))
    still = f'<text x="0" y="374" font-size="13">{row(16)}</text>'
    text = (f'<text x="600" y="374" text-anchor="end" font-size="13">√{it("N")} = {num(f"{math.sqrt(steps):.0f}")}'
            f'<tspan dx="18" class="m">returns to start </tspan>{num(back)}</text>'
            f'<text class="m" x="0" y="398" font-size="13">{vec("r")}{sub(it("N"))} = Σ{sub(it("j"))} Δ{vec("r")}{sub(it("j"))}'
            f'<tspan dx="26">⟨|{vec("r")}{sub(it("N"))}|²⟩ = {it("N")}</tspan></text>'
            f'<text class="m" x="600" y="398" text-anchor="end" font-size="12">16 steps for each of {total:,} commits</text>')
    if replay:  # a pen that runs along the whole walk uncovers it
        s = (f'<mask id="pen" maskUnits="userSpaceOnUse" x="0" y="0" width="600" height="350"><path {place} d="M0,0{moves(0, steps)}" '
             f'pathLength="1" stroke="#fff" stroke-width="{3.4 / scale:.2f}" stroke-linejoin="round" stroke-linecap="round" '
             'stroke-dasharray="1" stroke-dashoffset="1"><animate attributeName="stroke-dashoffset" values="1;0;0" keyTimes="0;.5;1" '
             f'dur="30s" repeatCount="indefinite"/></path></mask><g mask="url(#pen)">{body}{hot}</g>{ring}{still}{text}')
    else:  # the newest sixteen steps redraw, and N, r and |r| change with each step
        draw = (f'<path {attrs} stroke-dasharray="1"><animate attributeName="stroke-dashoffset" dur="3.2s" repeatCount="indefinite" '
                'values="1;0;0" keyTimes="0;.55;1"/></path>')
        live = "".join(f'<text x="0" y="374" font-size="13" opacity="0">{row(q)}'
                       f'{win(.55 * q / 16, .55 * (q + 1) / 16 if q < 16 else 1, 3.2)}</text>' for q in range(17))
        s = f'{body}<g class="anim">{draw}{live}</g><g class="still">{hot}{still}</g>{ring}{dot}{text}'
    label = (f"A wandering line of {steps} steps on a grid, sixteen for each commit, coloured by language. "
             "A ring marks where it started and a dot where it is now.")
    return frame(600, 410, label, theme, s, "path{fill:none}.w path{vector-effect:non-scaling-stroke;stroke-width:1.2px}")


def circles(commits, look, rows, theme, replay=False, kept=14, period=20):
    london, hours = ZoneInfo("Europe/London"), {}
    for commit in commits:
        local = commit.when.astimezone(london)
        hours.setdefault(look(commit.lang)[0], [0.0] * 168)[local.weekday() * 24 + local.hour] += 1
    smooth = lambda h: [sum(w * h[(j + i - 2) % 168] for i, w in enumerate((1, 2, 3, 2, 1))) / 9 for j in range(168)]
    order = [name for name, _, _ in rows]  # the largest language sits innermost
    bands = {name: smooth(hours[name]) for name in order}
    whole = [sum(bands[name][j] for name in order) for j in range(168)]
    turn = [cmath.exp(1j * (2 * math.pi * j / 168 - math.pi / 2)) for j in range(168)]
    radius = lambda value: .34 + .66 * value / max(whole)
    z = [radius(value) * turn[j] for j, value in enumerate(whole)]
    terms = sorted(((k, sum(z[j] * cmath.exp(-2j * math.pi * k * j / 168) for j in range(168)) / 168) for k in range(-84, 84)),
                   key=lambda term: -abs(term[1]))
    share = sum(abs(c) ** 2 for _, c in terms[:kept]) / sum(abs(c) ** 2 for _, c in terms)
    size = 190
    curve = [sum(c * cmath.exp(2j * math.pi * k * j / 336) for k, c in terms[:kept]) * size for j in range(337)]
    s = '<path class="sb" stroke-dasharray="1 4" d="' + "".join(
        f"M0 0L{n(200 * math.cos(a))} {n(200 * math.sin(a))}" for a in (2 * math.pi * i / 7 - math.pi / 2 for i in range(7))) + '"/>'
    for i, day in enumerate(DAYS):
        a = 2 * math.pi * (i + .5) / 7 - math.pi / 2
        s += f'<text class="m n" x="{n(218 * math.cos(a))}" y="{n(218 * math.sin(a) + 4)}" text-anchor="middle" font-size="13">{day}</text>'
    tops, low = [], [0.0] * 168
    for name in order:
        low = [a + b for a, b in zip(low, bands[name])]
        tops.append(low)
    colours = {name: colour for name, colour, _ in rows}
    for name, top in reversed(list(zip(order, tops))):  # painted from the outside in, one band for each language
        s += (f'<polygon fill="{colours[name]}" points="'
              + " ".join(f"{n((radius(top[j]) * turn[j]).real * size)},{n((radius(top[j]) * turn[j]).imag * size)}" for j in range(168)) + '"/>')
    s += f'<circle class="bgf" r="{n(.34 * size)}"/><circle class="pm" r="{n(.34 * size)}" fill-opacity=".14"/>'
    path = "M" + "L".join(f"{n(p.real)} {n(p.imag)}" for p in curve) + "Z"
    if replay:  # the curve is drawn as the chain goes round
        along = [0.0]
        for a, b in zip(curve, curve[1:]):
            along.append(along[-1] + abs(b - a))
        s += (f'<path class="sf" d="{path}" stroke-width="2" stroke-linejoin="round" stroke-dasharray="{n(along[-1])}" '
              f'stroke-dashoffset="{n(along[-1])}"><animate attributeName="stroke-dashoffset" dur="{period}s" repeatCount="indefinite" '
              f'values="{";".join(n(along[-1] - v) for v in along)}"/></path>')
    else:
        s += f'<path class="sf" d="{path}" stroke-width="2" stroke-linejoin="round"/>'

    def chain(i, angle, speed, moving):  # circle i rides on the rim of circle i - 1
        if i == kept:
            return '<circle class="hot" r="4.5"/>'
        k, c = terms[i]
        phase, r = math.degrees(cmath.phase(c)), abs(c) * size
        spin = (f'<animateTransform attributeName="transform" type="rotate" from="0" to="{360 * (k - speed)}" dur="{period}s" '
                'repeatCount="indefinite"/>' if moving and k != speed else "")
        rest = "" if moving else f' transform="rotate({n(360 * (k - speed) * 13 / 168)})"'
        rim = f'<circle class="sm" r="{n(r)}" stroke-opacity=".5"/>' if r > 1.2 else ""
        return (f'<g transform="rotate({phase - angle:.2f})"><g{rest}>{spin}{rim}<path class="sh" stroke-width="1.5" d="M0 0H{n(r)}"/>'
                f'<g transform="translate({n(r)},0)">{chain(i + 1, phase, k, moving)}</g></g></g>')

    def now(hour):  # the hour of the week and the point the chain has reached
        p = curve[2 * hour] / size
        return (f'<tspan x="-92">{DAYS[hour // 24]} {hour % 24:02d}:00</tspan>'
                f'<tspan x="26">{minus(f"{p.real:.2f}")} {"−" if p.imag > 0 else "+"} {abs(p.imag):.2f}i</tspan>')

    s += (f'<g class="anim">{chain(0, 0, 0, True)}</g><g class="still">{chain(0, 0, 0, False)}</g>'
          f'<text x="0" y="256" text-anchor="middle" font-size="13">{it("K")} = <tspan class="n" font-weight="600">{kept}</tspan>'
          f'<tspan class="m" dx="6">circles draw</tspan><tspan dx="6" class="n" font-weight="600">{round(100 * share)} %</tspan>'
          '<tspan class="m" dx="6">of my week</tspan></text>'
          f'<text class="m" x="0" y="281" text-anchor="middle" font-size="13">{it("z")}({it("t")}) = Σ{sub(it("k"))} {it("c")}{sub(it("k"))} '
          f'{it("e")}{sup("2π" + it("ikt") + "/" + it("T"))}</text>'
          f'<text x="-118" y="303" font-size="12.5">{it("t")} =</text><text x="2" y="303" font-size="12.5">{it("z")} =</text>'
          # one text for each hour of the week, on a strip that steps past a window one line high
          '<clipPath id="line"><rect x="-240" y="290" width="480" height="18"/></clipPath><g clip-path="url(#line)" class="t" font-size="12.5">'
          '<g class="anim"><g>' + "".join(f'<text y="{303 + 20 * hour}">{now(hour)}</text>' for hour in range(168))
          + f'<animateTransform attributeName="transform" type="translate" calcMode="discrete" dur="{period}s" repeatCount="indefinite" '
          f'values="{";".join(f"0 {-20 * hour}" for hour in range(168))}"/></g></g><g class="still"><text y="303">{now(13)}</text></g></g>')
    label = ("My week drawn as a closed curve around a clock face of seven days, in bands coloured by language. "
             f"A chain of {kept} turning circles traces a close copy of it.")
    return frame(480, 554, label, theme, f'<g transform="translate(240,236)">{s}</g>',
                 f"path,circle.sm{{fill:none}}.t text{{font-family:{MONO}}}")


def main():
    token = os.environ.get("LANG_TOKEN")
    if not token:
        sys.exit("LANG_TOKEN is not set")
    try:
        found = history(token)
        if not found:
            raise RuntimeError("no commits returned")
        names = languages(found, token)
    except Exception as error:  # the log is public, so print the type only
        sys.exit(f"Keeping the old pictures: {type(error).__name__}")
    commits = [Commit(when, int(sha[:3], 16), bytes.fromhex(sha[8:40]), name) for (when, sha, _), name in zip(found, names)]
    look, rows = palette(commits)
    (ROOT / "replay").mkdir(exist_ok=True)
    for name, draw in (("galton", lambda *a: galton(commits, look, rows, *a)), ("walk", lambda *a: walk(commits, look, *a)),
                       ("circles", lambda *a: circles(commits, look, rows, *a))):
        for theme in VARS:
            (ROOT / f"{name}-{theme}.svg").write_text(draw(theme), encoding="utf-8")
        (ROOT / "replay" / f"{name}.svg").write_text(draw("auto", True), encoding="utf-8")


if __name__ == "__main__":
    main()
