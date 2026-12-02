# ruff: noqa: T201, INP001 - command-line QA script, not app code
"""Compare the app's icons under two Font Awesome releases (for a major Renovate update).

Usage: .tox/e2e/bin/python skills/qa-pass/scripts/font_awesome_ab.py --old 6.7.2 \
           [--user testuser] [--paths paths.txt] [--browser chromium|firefox] [--out DIR]

Each page is loaded twice in the same browser against the local Docker app: as served, and with
every cdnjs font-awesome/<served version>/ request (stylesheet and webfonts) rewritten to --old.
Only Font Awesome differs between the two loads. Without --paths, the pages come from a crawl as
the user (one URL per route). In a paths file, one path per line; "anon " in front loads it
logged out (guest pages). Writes DIR/report.md and highlighted pixel diffs in DIR/diffs/.
"""

import argparse
import base64
import re
from collections import Counter
from pathlib import Path

from crawl import crawl
from playwright.sync_api import sync_playwright
from qa_common import BASE_URL
from qa_common import login
from qa_common import password_for

VIEWPORTS = {"desktop": (1440, 900), "phone": (390, 844)}
HIDE = "#djDebug,#djDebugRoot{display:none!important} *{caret-color:transparent!important}"
FA_URL = re.compile(r"cdnjs\.cloudflare\.com/ajax/libs/font-awesome/(\d+\.\d+\.\d+)/")

COLLECT_JS = r"""() => {
  const box = el => { const b = el.getBoundingClientRect();
    return [b.x + scrollX, b.y + scrollY, b.width, b.height].map(v => +v.toFixed(1)); };
  const shown = el => { const b = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return b.width > 0 && b.height > 0 && s.visibility !== 'hidden'; };
  const name = el => el.tagName.toLowerCase()
    + [...el.classList].slice(0, 3).map(c => '.' + c).join('');
  const unquote = family => family.trim().replace(/["']/g, '');
  const declared = new Set([...document.fonts].map(f => unquote(f.family)));
  const resolves = family => family.split(',').some(f => declared.has(unquote(f)));
  const hosts = 'button, a, .badge, .nav-link, label, td, th, li, h1, h2, h3, h4, h5, h6, p';
  const icons = [...document.querySelectorAll('i[class*="fa-"]')].filter(shown).map(el => {
    const host = el.closest(hosts) || el.parentElement;
    return { cls: [...el.classList].filter(c => c.startsWith('fa')).join(' '), box: box(el),
             host: box(host), hostName: name(host) };
  });
  const brokenFonts = [];
  document.querySelectorAll('body *').forEach(el => {
    for (const pseudo of ['::before', '::after']) {
      const s = getComputedStyle(el, pseudo);
      if (s.content !== 'none' && s.content !== 'normal' && /awesome/i.test(s.fontFamily)
          && shown(el) && !resolves(s.fontFamily)) {
        brokenFonts.push(name(el) + pseudo + ' ' + s.fontFamily);
      }
    }
  });
  const overflow = [...document.querySelectorAll('button, .btn, .badge, .nav-link')]
    .filter(el => shown(el) && el.querySelector('[class*="fa-"]'))
    .filter(el => el.scrollWidth > el.clientWidth + 1)
    .map(name);
  return { icons, brokenFonts, overflow, width: document.documentElement.scrollWidth,
           height: document.documentElement.scrollHeight, viewport: innerWidth };
}"""

PIXEL_JS = """async ([a, b]) => {
  const load = src => new Promise((ok, ko) => {
    const i = new Image(); i.onload = () => ok(i); i.onerror = ko; i.src = src;
  });
  const [ia, ib] = await Promise.all([load(a), load(b)]);
  const w = Math.min(ia.width, ib.width), h = Math.min(ia.height, ib.height);
  const c = document.createElement('canvas'); c.width = w; c.height = h;
  const x = c.getContext('2d');
  x.drawImage(ia, 0, 0); const da = x.getImageData(0, 0, w, h).data;
  x.clearRect(0, 0, w, h); x.drawImage(ib, 0, 0);
  const img = x.getImageData(0, 0, w, h); const db = img.data;
  let diff = 0;
  for (let p = 0; p < da.length; p += 4) {
    if (Math.abs(da[p]-db[p]) + Math.abs(da[p+1]-db[p+1]) + Math.abs(da[p+2]-db[p+2]) > 48) {
      diff++; db[p] = 255; db[p+1] = 0; db[p+2] = 0; db[p+3] = 255;
    } else { for (let k = 0; k < 3; k++) db[p+k] = db[p+k] * 0.25 + 191; }
  }
  x.putImageData(img, 0, 0);
  return { pct: diff / (w * h) * 100, png: diff ? c.toDataURL('image/png') : null };
}"""


def read_paths(args) -> list[tuple[str, bool]]:
    if args.paths:
        lines = [line.strip() for line in Path(args.paths).read_text().splitlines()]
        return [(line.removeprefix("anon "), line.startswith("anon ")) for line in lines if line]
    seen, _ = crawl(login(args.user), "/en/", args.limit)
    by_route = {}
    for url in sorted(seen, key=len):
        by_route.setdefault(re.sub(r"[0-9a-f-]{36}|\b\d+\b", "<id>", url.split("?")[0]), url)
    return [(url, False) for url in sorted(by_route.values())]


def logged_in_state(browser, user: str):
    context = browser.new_context()
    page = context.new_page()
    page.goto(f"{BASE_URL}/accounts/login/")
    page.fill("#id_login", user)
    page.fill("#id_password", password_for(user))
    page.press("#id_password", "Enter")
    page.wait_for_url(lambda url: "/accounts/login/" not in url)
    state = context.storage_state()
    context.close()
    return state


def load(browser, url, viewport, state, rewrite, shot):
    width, height = VIEWPORTS[viewport]
    context = browser.new_context(
        viewport={"width": width, "height": height}, storage_state=state, reduced_motion="reduce"
    )
    if rewrite:
        served, old = rewrite
        context.route(
            f"**/font-awesome/{served}/**",
            lambda route: route.continue_(url=route.request.url.replace(served, old)),
        )
    page = context.new_page()
    try:
        page.goto(BASE_URL + url, wait_until="domcontentloaded", timeout=30000)
        page.add_style_tag(content=HIDE)
        page.wait_for_load_state("networkidle", timeout=20000)
        page.evaluate("() => document.fonts.ready")
        page.wait_for_timeout(800)
        data = page.evaluate(COLLECT_JS)
        page.screenshot(path=str(shot), full_page=True, animations="disabled")
        return data
    finally:
        context.close()


def compare(old, new) -> dict:
    """Pair icons in document order: the two loads render the same markup."""
    sizes, hosts = Counter(), Counter()
    for a, b in zip(old["icons"], new["icons"], strict=False):
        if abs(a["box"][2] - b["box"][2]) > 0.5:
            sizes[(b["cls"], a["box"][2], b["box"][2])] += 1
        if abs(a["host"][2] - b["host"][2]) > 0.5 or abs(a["host"][3] - b["host"][3]) > 0.5:
            dw, dh = b["host"][2] - a["host"][2], b["host"][3] - a["host"][3]
            hosts[(b["hostName"], round(dw, 1), round(dh, 1))] += 1
    return {
        "icon_counts": (len(old["icons"]), len(new["icons"])),
        "sizes": sizes,
        "hosts": hosts,
        "broken_fonts": sorted(set(new["brokenFonts"]) - set(old["brokenFonts"])),
        "overflow": sorted(set(new["overflow"]) - set(old["overflow"])),
        "hscroll": new["width"] > new["viewport"] >= old["width"],
        "height": (old["height"], new["height"]),
    }


def data_url(path: Path) -> str:
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()


def report(rows, served, old, out: Path) -> str:
    sizes, hosts = Counter(), Counter()
    for row in rows:
        sizes.update(row["sizes"])
        hosts.update(row["hosts"])
    changed = sum(sizes.values())
    total = sum(row["icon_counts"][1] for row in rows)
    lines = [
        f"# Font Awesome {old} -> {served}",
        "",
        f"{len(rows)} page loads compared.",
        f"Icons whose box changed width: {changed} of {total}.",
        "",
        "## Problems",
    ]
    for row in rows:
        problems = [f"icon count {row['icon_counts']}"] if len(set(row["icon_counts"])) > 1 else []
        problems += [f"font not loaded: {f}" for f in row["broken_fonts"]]
        problems += [f"new overflow: {o}" for o in row["overflow"]]
        problems += ["new horizontal scroll"] if row["hscroll"] else []
        if abs(row["height"][0] - row["height"][1]) > 1:
            problems.append(f"page height {row['height'][0]} -> {row['height'][1]}")
        if problems:
            lines.append(f"- {row['key']}: " + "; ".join(problems))
    lines += ["", "## Icon width changes (class, old px -> new px, count)"]
    lines += [f"- `{cls}` {a} -> {b} x{n}" for (cls, a, b), n in sizes.most_common(40)]
    lines += ["", "## Containers whose size changed (dw, dh in px)"]
    lines += [f"- `{name}` dw={dw} dh={dh} x{n}" for (name, dw, dh), n in hosts.most_common(40)]
    lines += ["", f"## Pixel difference (diff images in {out / 'diffs'})"]
    ranked = sorted(rows, key=lambda row: -row["pixels"])
    lines += [f"- {row['pixels']:.2f}% {row['key']}" for row in ranked[:40]]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old", required=True, help="release to compare against, e.g. 6.7.2")
    parser.add_argument("--user", default="testuser")
    parser.add_argument("--paths")
    parser.add_argument("--limit", type=int, default=700, help="crawl limit")
    parser.add_argument("--browser", default="chromium", choices=["chromium", "firefox", "webkit"])
    parser.add_argument("--out", default="reports/font-awesome-ab")
    args = parser.parse_args()
    out = Path(args.out)
    (out / "shots").mkdir(parents=True, exist_ok=True)
    (out / "diffs").mkdir(exist_ok=True)
    served = FA_URL.search(login(args.user).get(f"{BASE_URL}/en/", timeout=30).text).group(1)
    rows = []
    with sync_playwright() as playwright:
        browser = getattr(playwright, args.browser).launch()
        state = logged_in_state(browser, args.user)
        differ = browser.new_page()
        for url, anon in read_paths(args):
            for viewport in VIEWPORTS:
                key = re.sub(r"[^a-z0-9]+", "-", url.lower()).strip("-")[:80] + f"__{viewport}"
                shots = [out / "shots" / f"{key}__{name}.png" for name in ("old", "new")]
                try:
                    pair = [
                        load(browser, url, viewport, None if anon else state, rewrite, shot)
                        for rewrite, shot in (((served, args.old), shots[0]), (None, shots[1]))
                    ]
                except Exception as error:
                    print(f"{key}: {error}")
                    continue
                row = {"key": key, **compare(*pair)}
                pixels = differ.evaluate(PIXEL_JS, [data_url(shots[0]), data_url(shots[1])])
                row["pixels"] = pixels["pct"]
                if pixels["png"]:
                    png = base64.b64decode(pixels["png"].split(",", 1)[1])
                    (out / "diffs" / f"{key}.png").write_bytes(png)
                rows.append(row)
                print(f"{key}: {sum(row['sizes'].values())} icons resized, {row['pixels']:.2f}%")
        browser.close()
    (out / "report.md").write_text(report(rows, served, args.old, out))
    print(f"Report: {out / 'report.md'}")


if __name__ == "__main__":
    main()
