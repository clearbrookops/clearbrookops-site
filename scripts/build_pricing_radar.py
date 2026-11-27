"""
Live B2B SaaS Pricing Change Radar generator for clearbrookops.com/pricing-radar.html.
Fetches real public /pricing pages, extracts clean visible prices & tiers, diffs against
data/pricing_radar.json, and renders an interactive Swiss-editorial static index page.
Runs weekly at ₹0 via GitHub Actions and links directly into Clearbrook Ops' live Apify Actor #2.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "data" / "pricing_radar.json"
OUT_HTML = ROOT / "pricing-radar.html"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

VENDORS = [
    ("Linear", "Product & Issue Tracking", "https://linear.app/pricing"),
    ("Supabase", "Developer Infrastructure", "https://supabase.com/pricing"),
    ("Basecamp", "Project Management", "https://basecamp.com/pricing"),
    ("PostHog", "Product Analytics", "https://posthog.com/pricing"),
    ("Vercel", "Developer Infrastructure", "https://vercel.com/pricing"),
    ("Neon", "Developer Infrastructure", "https://neon.tech/pricing"),
    ("Render", "Developer Infrastructure", "https://render.com/pricing"),
    ("Railway", "Developer Infrastructure", "https://railway.com/pricing"),
    ("Resend", "Developer Infrastructure", "https://resend.com/pricing"),
    ("Clerk", "Auth & Identity", "https://clerk.com/pricing"),
    ("Sentry", "Monitoring & Observability", "https://sentry.io/pricing/"),
    ("Better Stack", "Monitoring & Observability", "https://betterstack.com/pricing"),
    ("Cal.com", "Scheduling & Sales", "https://cal.com/pricing"),
    ("Loom", "Async Video & Comms", "https://www.loom.com/pricing"),
    ("Notion", "Docs & Workspace", "https://www.notion.com/pricing"),
    ("Coda", "Docs & Workspace", "https://coda.io/pricing"),
    ("Figma", "Design & Prototyping", "https://www.figma.com/pricing/"),
    ("Framer", "Web & Design", "https://www.framer.com/pricing/"),
    ("Webflow", "Web & Design", "https://webflow.com/pricing"),
    ("n8n", "Workflow Automation", "https://n8n.io/pricing/"),
    ("Make", "Workflow Automation", "https://www.make.com/en/pricing"),
    ("Zapier", "Workflow Automation", "https://zapier.com/pricing"),
    ("Airtable", "Database & Ops", "https://www.airtable.com/pricing"),
    ("ClickUp", "Project Management", "https://clickup.com/pricing"),
    ("Omnisend", "Email & E-Com Marketing", "https://www.omnisend.com/pricing/"),
    ("Klaviyo", "Email & E-Com Marketing", "https://www.klaviyo.com/pricing"),
    ("Mailchimp", "Email & E-Com Marketing", "https://mailchimp.com/pricing/marketing/"),
    ("Stripe", "Payments & Billing", "https://stripe.com/pricing"),
    ("Retool", "Internal Tools", "https://retool.com/pricing"),
    ("Plausible", "Product Analytics", "https://plausible.io/#pricing"),
]

PRICE_RE = re.compile(
    r"(?:US)?(?P<sym>[$€£])\s*(?P<num>\d{1,4}(?:,\d{3})*(?:\.\d{1,2})?)\s*"
    r"(?P<unit>(?:/|\s+per\s+)(?:mo|month|yr|year|user|seat|member|active\s+user))?",
    re.I,
)

TIER_KEYWORDS = [
    "Free", "Hobby", "Starter", "Basic", "Essentials", "Standard", "Plus",
    "Pro", "Growth", "Team", "Business", "Scale", "Organization", "Enterprise", "Custom",
]


def parse_vendor(name: str, category: str, url: str) -> Dict[str, Any] | None:
    try:
        resp = requests.get(url, headers=HEADERS, timeout=12, allow_redirects=True)
        if resp.status_code >= 400 or not resp.text:
            return None
        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in soup(["script", "style", "noscript", "svg", "nav", "footer"]):
            tag.decompose()
        body_text = re.sub(r"\s+", " ", soup.get_text(" ")).strip()
        low = body_text.lower()
        if len(body_text) < 200 or any(b in low for b in ["just a moment", "attention required", "verify you are human"]):
            return None

        # Extract deduplicated headline plan prices (keep $0 free tier + >= $1 plan prices; skip $0.01/GB micro-overages)
        seen_prices: Dict[float, str] = {}
        for m in PRICE_RE.finditer(body_text):
            sym = m.group("sym")
            num_raw = m.group("num")
            val = float(num_raw.replace(",", ""))
            if val > 2500 or (0 < val < 1.0):
                continue
            unit = (m.group("unit") or "").lower().replace(" per ", "/")
            unit = unit.replace("month", "mo").replace("year", "yr").strip()
            formatted = f"{sym}{num_raw}{unit}"
            if val not in seen_prices or (unit and not seen_prices[val].endswith(("mo", "yr"))):
                seen_prices[val] = formatted

        prices = [seen_prices[k] for k in sorted(seen_prices.keys())[:6]]

        # Extract tier headings
        heading_blob = " | ".join(
            re.sub(r"\s+", " ", h.get_text(" ")).strip()
            for h in soup.find_all(["h1", "h2", "h3", "h4"])
        )
        tiers = [t for t in TIER_KEYWORDS if re.search(rf"\b{re.escape(t)}\b", heading_blob, re.I)][:6]

        if not prices and len(tiers) < 2:
            return None

        has_free = any(p.startswith(("$0", "€0", "£0")) for p in prices) or "Free" in tiers or "Hobby" in tiers
        has_enterprise = "Enterprise" in tiers or "enterprise" in low
        has_annual = bool(re.search(r"(billed\s+annually|save\s+\d+%|annual\s+billing|yearly)", low))
        fp = hashlib.sha256(f"{prices}|{tiers}".encode()).hexdigest()[:12]

        return {
            "vendor": name,
            "category": category,
            "url": resp.url,
            "prices": prices,
            "tiers": tiers,
            "hasFreeTier": has_free,
            "hasEnterpriseTier": has_enterprise,
            "hasAnnualDiscount": has_annual,
            "fingerprint": fp,
        }
    except Exception:
        return None


def render_html(records: List[Dict[str, Any]], updated_utc: str) -> str:
    free_cnt = sum(1 for r in records if r["hasFreeTier"])
    ent_cnt = sum(1 for r in records if r["hasEnterpriseTier"])
    changed_cnt = sum(1 for r in records if r.get("status") == "CHANGED")

    rows_html = []
    for r in records:
        price_pills = (
            " ".join(f'<span class="p-pill mono">{html.escape(p)}</span>' for p in r["prices"][:5])
            if r["prices"]
            else '<span class="muted">Custom / Contact</span>'
        )
        tiers_txt = html.escape(" · ".join(r["tiers"][:5]) or "Standard / Custom")
        flags = []
        if r["hasFreeTier"]:
            flags.append('<span class="flag green">Free Tier</span>')
        if r["hasEnterpriseTier"]:
            flags.append('<span class="flag">Enterprise</span>')
        if r.get("status") == "CHANGED":
            flags.append('<span class="flag changed">Changed</span>')
        data_attr = (
            f'data-search="{html.escape((r["vendor"] + " " + r["category"] + " " + " ".join(r["tiers"])).lower())}" '
            f'data-free="{str(r["hasFreeTier"]).lower()}" '
            f'data-ent="{str(r["hasEnterpriseTier"]).lower()}"'
        )
        rows_html.append(
            f"""          <tr {data_attr}>
            <td>
              <a class="v-name" href="{html.escape(r["url"])}" target="_blank" rel="noopener">{html.escape(r["vendor"])} ↗</a>
              <div class="v-cat">{html.escape(r["category"])}</div>
            </td>
            <td>{price_pills}</td>
            <td class="tiers-col">{tiers_txt}</td>
            <td><div class="flag-row">{"".join(flags) or '<span class="muted">—</span>'}</div></td>
          </tr>"""
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Live B2B SaaS Pricing Radar — Clearbrook Ops</title>
  <meta name="description" content="Live automated index tracking visible pricing tiers, free plans, and enterprise packaging across {len(records)} popular B2B SaaS products. Powered by Clearbrook Ops." />
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet" />
  <style>
    :root {{
      --bg: #f4f1ea;
      --surface: #ffffff;
      --surface-2: #faf9f5;
      --dark: #11110f;
      --line: rgba(19, 19, 17, 0.09);
      --line-hi: rgba(19, 19, 17, 0.22);
      --ink: #131311;
      --ink-2: #55524a;
      --ink-3: #868277;
      --green: #166534;
      --green-soft: rgba(22, 101, 52, 0.09);
    }}
    *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
    html, body {{ overflow-x: clip; }}
    body {{
      background: var(--bg);
      color: var(--ink);
      font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      font-variant-numeric: tabular-nums;
      line-height: 1.55;
      -webkit-font-smoothing: antialiased;
    }}
    main, section, header, footer, div {{ min-width: 0; }}
    .mono {{ font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, monospace; }}
    .wrap {{ width: 100%; max-width: 1120px; margin: 0 auto; padding: 0 clamp(18px, 3vw, 36px); }}
    .topbar {{
      position: sticky; top: 0; z-index: 50;
      background: rgba(244, 241, 234, 0.9);
      backdrop-filter: blur(14px);
      border-bottom: 1px solid var(--line);
    }}
    .nav-inner {{ height: 60px; display: flex; align-items: center; justify-content: space-between; gap: 16px; }}
    .brand {{ display: inline-flex; align-items: center; gap: 10px; text-decoration: none; color: var(--ink); }}
    .mark {{ width: 24px; height: 24px; border-radius: 6px; background: var(--ink); color: var(--surface); display: grid; place-items: center; font-size: 0.62rem; font-weight: 600; }}
    .brand-txt {{ font-size: 0.88rem; font-weight: 600; letter-spacing: -0.02em; }}
    .nav-links {{ display: flex; align-items: center; gap: 22px; font-size: 0.81rem; }}
    .nav-links a {{ color: var(--ink-2); text-decoration: none; font-weight: 500; }}
    .nav-links a:hover {{ color: var(--ink); }}
    .nav-btn {{ padding: 7px 14px; border-radius: 7px; background: var(--ink); color: var(--surface) !important; font-size: 0.77rem; }}
    .hero {{ padding: clamp(44px, 6vh, 72px) 0 36px; border-bottom: 1px solid var(--line); }}
    .kicker {{ font-size: 0.7rem; text-transform: uppercase; letter-spacing: 0.09em; color: var(--green); margin-bottom: 14px; }}
    h1 {{ font-size: clamp(2rem, 3.8vw, 2.85rem); font-weight: 500; letter-spacing: -0.04em; line-height: 1.08; margin-bottom: 14px; }}
    .lead {{ font-size: 0.95rem; color: var(--ink-2); max-width: 640px; margin-bottom: 24px; }}
    .kpi-row {{ display: flex; flex-wrap: wrap; gap: 28px; padding-top: 20px; border-top: 1px solid var(--line); }}
    .kpi-v {{ font-size: 1.25rem; font-weight: 600; letter-spacing: -0.02em; }}
    .kpi-l {{ font-size: 0.72rem; color: var(--ink-3); }}
    .table-band {{ background: var(--surface); border-bottom: 1px solid var(--line); padding: 36px 0 56px; }}
    .toolbar {{ display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; margin-bottom: 20px; }}
    .search-box {{
      width: min(340px, 100%);
      padding: 9px 13px;
      border: 1px solid var(--line-hi);
      border-radius: 8px;
      background: var(--surface-2);
      font-family: inherit;
      font-size: 0.84rem;
      color: var(--ink);
    }}
    .filter-row {{ display: flex; gap: 6px; flex-wrap: wrap; }}
    .f-btn {{
      border: 1px solid var(--line-hi);
      background: var(--surface);
      color: var(--ink-2);
      font-family: inherit;
      font-size: 0.77rem;
      font-weight: 500;
      padding: 7px 12px;
      border-radius: 7px;
      cursor: pointer;
    }}
    .f-btn.active {{ background: var(--ink); color: var(--surface); border-color: var(--ink); }}
    .tbl-wrap {{ overflow-x: auto; border: 1px solid var(--line); border-radius: 10px; }}
    table {{ width: 100%; border-collapse: collapse; min-width: 720px; font-size: 0.84rem; }}
    th, td {{ text-align: left; padding: 13px 16px; border-bottom: 1px solid var(--line); vertical-align: top; }}
    th {{ font-size: 0.68rem; text-transform: uppercase; letter-spacing: 0.08em; color: var(--ink-3); background: var(--surface-2); }}
    tr:last-child td {{ border-bottom: none; }}
    .v-name {{ font-weight: 600; color: var(--ink); text-decoration: none; }}
    .v-name:hover {{ color: var(--green); text-decoration: underline; }}
    .v-cat {{ font-size: 0.72rem; color: var(--ink-3); margin-top: 2px; }}
    .p-pill {{
      display: inline-block;
      background: var(--bg);
      border: 1px solid var(--line);
      border-radius: 5px;
      padding: 2px 7px;
      font-size: 0.73rem;
      margin: 0 4px 4px 0;
    }}
    .tiers-col {{ color: var(--ink-2); font-size: 0.81rem; }}
    .flag-row {{ display: flex; flex-wrap: wrap; gap: 5px; }}
    .flag {{ font-size: 0.68rem; font-weight: 500; padding: 2px 8px; border-radius: 5px; background: var(--bg); color: var(--ink-2); }}
    .flag.green {{ background: var(--green-soft); color: var(--green); }}
    .flag.changed {{ background: var(--ink); color: var(--surface); }}
    .muted {{ color: var(--ink-3); font-size: 0.78rem; }}
    .cta-band {{ background: var(--dark); color: #f4f1ea; padding: 48px 0; }}
    .cta-flex {{ display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 20px; }}
    .cta-flex h2 {{ font-size: 1.45rem; font-weight: 500; letter-spacing: -0.03em; margin-bottom: 6px; }}
    .cta-flex p {{ font-size: 0.88rem; color: #a4a095; max-width: 540px; }}
    .btn-cream {{
      display: inline-flex; align-items: center; padding: 11px 18px; border-radius: 8px;
      background: #f4f1ea; color: #11110f; text-decoration: none; font-size: 0.83rem; font-weight: 600;
    }}
    .btn-cream:hover {{ background: #ffffff; }}
    footer {{ padding: 26px 0 40px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; font-size: 0.78rem; color: var(--ink-3); }}
    footer a {{ color: var(--ink-2); text-decoration: none; }}
    footer a:hover {{ color: var(--ink); }}
  </style>
</head>
<body>
  <header class="topbar">
    <div class="wrap nav-inner">
      <a class="brand" href="./"><span class="mark">CB</span><span class="brand-txt">Clearbrook Ops</span></a>
      <nav class="nav-links" aria-label="Primary">
        <a href="./">Home</a>
        <a href="./support.html">Support</a>
        <a href="./privacy.html">Privacy</a>
        <a class="nav-btn" href="https://apify.com/clearbrookops/saas-pricing-plan-change-monitor" target="_blank" rel="noopener">Track Your Competitors ↗</a>
      </nav>
    </div>
  </header>

  <main>
    <section class="hero">
      <div class="wrap">
        <div class="kicker mono">Auto-Updated Weekly · Powered by Clearbrook Ops Apify Actor</div>
        <h1>Live B2B SaaS Pricing Radar</h1>
        <p class="lead">
          Verified visible pricing points, plan tiers, and free/enterprise flags pulled directly from live public <code>/pricing</code> pages—zero hand-copied spreadsheets, zero stale blog tables.
        </p>
        <div class="kpi-row mono">
          <div><div class="kpi-v">{len(records)}</div><div class="kpi-l">Live Verified SaaS Pages</div></div>
          <div><div class="kpi-v">{free_cnt}</div><div class="kpi-l">Offer a Free Tier</div></div>
          <div><div class="kpi-v">{ent_cnt}</div><div class="kpi-l">List Enterprise Plans</div></div>
          <div><div class="kpi-v">{changed_cnt}</div><div class="kpi-l">Changed Since Last Scan</div></div>
          <div><div class="kpi-v">{updated_utc}</div><div class="kpi-l">Last Automated Scan</div></div>
        </div>
      </div>
    </section>

    <section class="table-band">
      <div class="wrap">
        <div class="toolbar">
          <input class="search-box" id="searchInput" type="search" placeholder="Filter vendor, category, or tier (e.g. Linear, Dev, Pro)..." oninput="applyFilter()" />
          <div class="filter-row">
            <button class="f-btn active" onclick="setMode('all', this)">All ({len(records)})</button>
            <button class="f-btn" onclick="setMode('free', this)">Free Tier ({free_cnt})</button>
            <button class="f-btn" onclick="setMode('ent', this)">Enterprise ({ent_cnt})</button>
          </div>
        </div>
        <div class="tbl-wrap">
          <table>
            <thead>
              <tr>
                <th style="width:24%">Vendor</th>
                <th style="width:30%">Visible Prices Extracted</th>
                <th style="width:28%">Detected Plan Tiers</th>
                <th style="width:18%">Signals</th>
              </tr>
            </thead>
            <tbody id="radarBody">
{chr(10).join(rows_html)}
            </tbody>
          </table>
        </div>
      </div>
    </section>

    <section class="cta-band">
      <div class="wrap cta-flex">
        <div>
          <h2>Want automated diff alerts on your own competitors?</h2>
          <p>Run the exact engine behind this page on any list of SaaS pricing URLs via Apify Store (<code>$5 / 1,000</code> pages checked, API &amp; MCP ready)—or email us for white-label competitor comparison packs.</p>
        </div>
        <a class="btn-cream" href="https://apify.com/clearbrookops/saas-pricing-plan-change-monitor" target="_blank" rel="noopener">Run Pricing Monitor on Apify ↗</a>
      </div>
    </section>

    <div class="wrap">
      <footer>
        <span>© 2026 Clearbrook Ops</span>
        <span>
          <a href="./">Home</a> ·
          <a href="./support.html">Support</a> ·
          <a href="./privacy.html">Privacy</a> ·
          <a href="mailto:harsh@clearbrookops.com">harsh@clearbrookops.com</a>
        </span>
      </footer>
    </div>
  </main>

  <script>
    let filterMode = "all";
    function setMode(m, btn) {{
      filterMode = m;
      document.querySelectorAll(".f-btn").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      applyFilter();
    }}
    function applyFilter() {{
      const q = (document.getElementById("searchInput").value || "").trim().toLowerCase();
      document.querySelectorAll("#radarBody tr").forEach(tr => {{
        const matchesQ = !q || tr.dataset.search.includes(q);
        const matchesM =
          filterMode === "all" ||
          (filterMode === "free" && tr.dataset.free === "true") ||
          (filterMode === "ent" && tr.dataset.ent === "true");
        tr.style.display = (matchesQ && matchesM) ? "" : "none";
      }});
    }}
  </script>
</body>
</html>
"""


def main() -> None:
    prev_map: Dict[str, str] = {}
    if DATA_FILE.exists():
        try:
            old = json.loads(DATA_FILE.read_text(encoding="utf-8"))
            for item in old.get("vendors", []):
                prev_map[item["vendor"]] = item.get("fingerprint", "")
        except Exception:
            pass

    found: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=10) as ex:
        futs = {ex.submit(parse_vendor, n, c, u): n for n, c, u in VENDORS}
        for fut in as_completed(futs):
            rec = fut.result()
            if rec:
                old_fp = prev_map.get(rec["vendor"])
                rec["status"] = "CHANGED" if (old_fp and old_fp != rec["fingerprint"]) else "LIVE"
                found.append(rec)

    found.sort(key=lambda r: (r["category"], r["vendor"].lower()))
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d UTC")

    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    DATA_FILE.write_text(
        json.dumps({"updatedAt": now_utc, "count": len(found), "vendors": found}, indent=2),
        encoding="utf-8",
    )
    OUT_HTML.write_text(render_html(found, now_utc), encoding="utf-8")
    print(f"PRICING_RADAR_BUILT: {len(found)}/{len(VENDORS)} live verified vendors -> {OUT_HTML}")


if __name__ == "__main__":
    main()
