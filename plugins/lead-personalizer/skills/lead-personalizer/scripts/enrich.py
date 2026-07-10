#!/usr/bin/env python3
"""
lead-personalizer enrichment engine.

Two subcommands:

  derive   ZoomInfo CSV in  ->  intermediate CSV (with pz_* firmographic columns)
                                + domains.txt (unique company domains for the web pass)

  finalize intermediate CSV + webpass.json in  ->  final enriched CSV
                                + report.md (segment counts + QA flags)

Everything campaign-specific (trade map, pain lines, copy templates, offer)
lives in a JSON config so this script never has to change between campaigns.

Usage:
  python3 enrich.py derive   --in leads.csv  --config cfg.json --out-dir OUT [--today YYYY-MM-DD]
  python3 enrich.py finalize --base OUT/base.csv --webpass OUT/webpass.json --config cfg.json --out-dir OUT
"""
import argparse, csv, json, os, re, sys
from datetime import datetime, date
from collections import Counter, defaultdict

# ------------------------------------------------------------------ helpers

class SafeDict(dict):
    def __missing__(self, k):  # unknown {placeholder} -> empty, never crash
        return ""

def fmt(tpl, **kw):
    out = tpl.format_map(SafeDict(**kw))
    out = re.sub(r"\s+", " ", out).strip()
    out = re.sub(r"\s+([,.])", r"\1", out)
    return out

def parse_zi_date(s):
    s = (s or "").strip()
    if not s:
        return None
    for f in ("%B %d, %Y", "%b %d, %Y", "%m/%d/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            continue
    return None

def norm_domain(s):
    s = (s or "").strip().lower()
    s = re.sub(r"^https?://", "", s).split("/")[0]
    return s

def money_k(thousands):
    try:
        v = int(float(thousands))
    except (TypeError, ValueError):
        return None
    if v <= 0:
        return None
    return f"${v/1000:.1f}M".replace(".0M", "M") if v >= 1000 else f"${v}K"

GRADE_RANK = {"A+": 5, "A": 4, "A-": 3, "B": 2, "C": 1, "D": 0, "F": -1}

# US state name -> abbrev (for state x trade pain lookups)
STATE_ABBR = {
    "alabama":"AL","alaska":"AK","arizona":"AZ","arkansas":"AR","california":"CA",
    "colorado":"CO","connecticut":"CT","delaware":"DE","florida":"FL","georgia":"GA",
    "hawaii":"HI","idaho":"ID","illinois":"IL","indiana":"IN","iowa":"IA","kansas":"KS",
    "kentucky":"KY","louisiana":"LA","maine":"ME","maryland":"MD","massachusetts":"MA",
    "michigan":"MI","minnesota":"MN","mississippi":"MS","missouri":"MO","montana":"MT",
    "nebraska":"NE","nevada":"NV","new hampshire":"NH","new jersey":"NJ","new mexico":"NM",
    "new york":"NY","north carolina":"NC","north dakota":"ND","ohio":"OH","oklahoma":"OK",
    "oregon":"OR","pennsylvania":"PA","rhode island":"RI","south carolina":"SC",
    "south dakota":"SD","tennessee":"TN","texas":"TX","utah":"UT","vermont":"VT",
    "virginia":"VA","washington":"WA","west virginia":"WV","wisconsin":"WI","wyoming":"WY",
}

def state_abbr(s):
    s = (s or "").strip()
    if len(s) == 2:
        return s.upper()
    return STATE_ABBR.get(s.lower(), "")

# ------------------------------------------------------------------ defaults
# Baked-in copy templates. Any key can be overridden in config["compose"].
# Placeholders available: first_name company employees company_age trade state
# size_phrase role funding_amount funding_round web_fact trade_pain
# universal_hook agency sender cta_email cta_sms

DEFAULT_COMPOSE = {
  "email": {
    "web_fact":    "{first_name} — saw {web_fact} Companies scaling like that usually outgrow the coverage they bought early on, and it's {trade_pain} that quietly becomes the exposure. {cta_email}",
    "funding":     "{first_name} — congrats on the {funding_round} ({funding_amount}). The coverage that fit {company} before the raise rarely fits the headcount and obligations that come after, and {trade_pain} is where the gap shows up first. {cta_email}",
    "new_in_role": "{first_name} — new {role}s usually inherit policies nobody has re-quoted in years. For {size_phrase} in {trade}, {trade_pain} is the one worth a fresh look in your first year. {cta_email}",
    "legacy":      "{first_name} — {company_age} years in, most {trade} operators are auto-renewing coverage nobody has re-shopped in a decade, which usually means {trade_pain}. {cta_email}",
    "default":     "{first_name} — most {trade} operators running {size_phrase} tell us {trade_pain} is handled by whoever has time, not by design. {cta_email}"
  },
  "sms": {
    "web_fact":    "{first_name} - {sender} here. Saw {web_fact_short} Quick q on {company}'s coverage - worth 2 min?",
    "funding":     "{first_name} - {sender} w/ {agency}. Congrats on the {funding_round}. Coverage usually lags a raise - quick q on {company}?",
    "new_in_role": "{first_name} - {sender} w/ {agency}. New {role}s usually re-shop old policies. Worth a look at {company}'s GL?",
    "legacy":      "{first_name} - {sender} w/ {agency}. {company_age} yrs of auto-renewals usually = overpaying on GL. Dec page = same-day quote?",
    "default":     "{first_name} - {sender} w/ {agency}. We place {trade} crews on GL. {cta_sms}"
  }
}

def compose_tpl(cfg, channel, branch):
    c = cfg.get("compose", {}).get(channel, {})
    return c.get(branch) or DEFAULT_COMPOSE[channel][branch]

# ------------------------------------------------------------------ config

def load_config(path):
    if not path or not os.path.exists(path):
        print(f"[warn] no config at {path}; using empty config (generic copy).", file=sys.stderr)
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)

def resolve_trade(row, cfg):
    """Map SIC/NAICS codes (or industry) to a trade label via config."""
    sic_map   = cfg.get("sic_to_trade", {})
    naics_map = cfg.get("naics_to_trade", {})
    for col in ("SIC Code 1", "SIC Code 2"):
        code = (row.get(col, "") or "").strip()
        if code in sic_map:
            return sic_map[code]
    for col in ("NAICS Code 1", "NAICS Code 2"):
        code = (row.get(col, "") or "").strip()
        if code in naics_map:
            return naics_map[code]
    # fall back to sub-industry map, then a generic label
    subi = (row.get("Primary Sub-Industry", "") or "").strip()
    if subi in cfg.get("subindustry_to_trade", {}):
        return cfg["subindustry_to_trade"][subi]
    return (row.get("Primary Industry", "") or "your trade").strip().lower() or "your trade"

def resolve_pain(trade, st, cfg):
    """state x trade pain wins over trade pain wins over generic."""
    stp = cfg.get("state_trade_pain", {})
    if st and f"{st}|{trade}" in stp:
        return stp[f"{st}|{trade}"]
    if st and f"{st}|*" in stp:
        return stp[f"{st}|*"]
    tp = cfg.get("trade_pain", {})
    if trade in tp:
        return tp[trade]
    return cfg.get("universal_pain", "coverage nobody has re-quoted in years")

# ------------------------------------------------------------------ derive

PZ_COLS = [
    "pz_role","pz_founder_flag","pz_tenure_bucket","pz_company_age",
    "pz_size_phrase","pz_group_size_bucket","pz_trade","pz_state_abbr",
    "pz_multistate_flag","pz_funding_line","pz_pain_line","pz_qa_flags",
    "pz_web_fact","pz_first_line_email","pz_sms_opener",
]

def derive(args):
    cfg = load_config(args.config)
    today = datetime.strptime(args.today, "%Y-%m-%d").date() if args.today else date.today()
    acc_min = GRADE_RANK.get(cfg.get("min_accuracy_grade", "B"), 2)

    with open(args.infile, encoding="utf-8-sig", errors="replace") as f:
        rows = list(csv.DictReader(f))

    seen_contact, seen_email = set(), set()
    kept, dropped_dupes = [], 0
    domains = {}

    for r in rows:
        cid = (r.get("ZoomInfo Contact ID","") or "").strip()
        email = (r.get("Email Address","") or "").strip().lower()
        if (cid and cid in seen_contact) or (email and email in seen_email):
            dropped_dupes += 1
            continue
        if cid: seen_contact.add(cid)
        if email: seen_email.add(email)

        flags = []
        title = (r.get("Job Title","") or "").lower()
        func  = (r.get("Job Function","") or "")

        # role
        if "chief financial" in title or func.startswith("Finance"):
            role = "CFO"
        elif "chief technolog" in title or "chief information" in title or "Engineering" in func:
            role = "CTO"
        elif "chief operating" in title or "Operations" in func:
            role = "COO"
        elif any(w in title for w in ("owner","president","principal")) and "vice" not in title:
            role = "owner"
        else:
            role = "CEO"
        r["pz_role"] = role

        # founder
        founded = None
        fy = (r.get("Founded Year","") or "").strip()
        if fy.isdigit():
            founded = int(fy)
        start = parse_zi_date(r.get("Job Start Date",""))
        founder = any(w in title for w in ("founder","owner"))
        if not founder and start and founded and abs(start.year - founded) <= 1:
            founder = True
        r["pz_founder_flag"] = "founder" if founder else "hired_exec"

        # tenure
        if start and start > today:
            flags.append("future job-start date")
            r["pz_tenure_bucket"] = "unknown"
        elif start:
            months = (today.year-start.year)*12 + (today.month-start.month)
            r["pz_tenure_bucket"] = ("new_in_role" if months < 12
                                     else "establishing" if months < 36 else "veteran")
        else:
            r["pz_tenure_bucket"] = "unknown"

        # company age
        r["pz_company_age"] = str(today.year - founded) if founded else ""

        # size
        emp = None
        es = (r.get("Employees","") or "").strip()
        if es.isdigit():
            emp = int(es)
        r["pz_size_phrase"] = f"a {emp}-person shop" if emp else "a lean crew"
        r["pz_group_size_bucket"] = (
            "micro (<10)" if emp is not None and emp < 10 else
            "small (10-49)" if emp is not None and emp < 50 else
            "mid (50-99)" if emp is not None and emp < 100 else
            "large (100+)" if emp is not None else "unknown")

        # trade + geo + pain
        st = state_abbr(r.get("Person State","") or r.get("Company State",""))
        trade = resolve_trade(r, cfg)
        r["pz_trade"] = trade
        r["pz_state_abbr"] = st
        r["pz_pain_line"] = resolve_pain(trade, st, cfg)

        pst = state_abbr(r.get("Person State",""))
        cst = state_abbr(r.get("Company State",""))
        nloc = (r.get("Number of Locations","") or "").strip()
        multi = (nloc.isdigit() and int(nloc) > 1) or (pst and cst and pst != cst)
        r["pz_multistate_flag"] = "multistate" if multi else "single"

        # funding (recent, non-debt only)
        r["pz_funding_line"] = ""
        famt = money_k(r.get("Recent Funding Amount (in 000s USD)",""))
        fdate = parse_zi_date(r.get("Recent Funding Date",""))
        fround = (r.get("Recent Funding Round","") or "").strip()
        recency = cfg.get("funding_recency_days", 730)
        if famt and fdate and fround.lower() != "debt" and (today - fdate).days <= recency:
            r["pz_funding_line"] = f"{fround} ({famt})"

        # QA flags
        grade = (r.get("Contact Accuracy Grade","") or "").strip()
        if GRADE_RANK.get(grade, 99) < acc_min:
            flags.append(f"low accuracy ({grade or 'n/a'})")
        if not email:
            flags.append("no email")
        if not (r.get("Mobile phone","") or "").strip():
            flags.append("no mobile (email-only)")
        r["pz_qa_flags"] = "; ".join(flags)

        # placeholders filled in finalize
        r["pz_web_fact"] = ""
        r["pz_first_line_email"] = ""
        r["pz_sms_opener"] = ""

        d = norm_domain(r.get("Website",""))
        if d:
            domains.setdefault(d, []).append(r)
        kept.append(r)

    # write intermediate CSV
    os.makedirs(args.out_dir, exist_ok=True)
    fields = list(rows[0].keys()) if rows else []
    for c in PZ_COLS:
        if c not in fields:
            fields.append(c)
    base = os.path.join(args.out_dir, "base.csv")
    with open(base, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader(); w.writerows(kept)

    dfile = os.path.join(args.out_dir, "domains.txt")
    with open(dfile, "w", encoding="utf-8") as f:
        f.write("\n".join(sorted(domains)))

    print(json.dumps({
        "input_rows": len(rows),
        "kept": len(kept),
        "dropped_duplicates": dropped_dupes,
        "unique_domains": len(domains),
        "flagged_rows": sum(1 for r in kept if r["pz_qa_flags"]),
        "base_csv": base,
        "domains_txt": dfile,
    }, indent=2))

# ------------------------------------------------------------------ finalize

# words a clause must never end on — trimming these stops "...liquor retailers on."
TAIL_STOPWORDS = {
    "is","was","are","that","the","a","an","on","in","of","and","with","for",
    "to","their","its","at","by","as","from","or","but","which","who","this",
    "into","over","under","via","per","than","then","so","if","it","they",
}
SMS_FACT_LIMIT = 62
SMS_FACT_MIN = 25

def shorten_fact(fact, limit=SMS_FACT_LIMIT):
    """Trim a web fact to an SMS-safe clause that ends on a real word.

    Returns "" when the fact can't be shortened into something that reads
    cleanly; callers should fall back to a non-fact template in that case.
    """
    fact = re.sub(r"\s+", " ", fact or "").strip()
    if not fact:
        return ""
    # prefer the first sentence
    cand = re.split(r"(?<=[.!?])\s+", fact)[0].rstrip(".!?")
    if len(cand) > limit:
        cut = cand[:limit]
        # prefer a clause boundary, else the last whole word
        boundary = max(cut.rfind(","), cut.rfind(";"), cut.rfind(" — "))
        cut = cut[:boundary] if boundary > SMS_FACT_MIN else cut.rsplit(" ", 1)[0]
        cand = cut
    words = cand.split()
    while words and words[-1].lower().strip(",;:'\"") in TAIL_STOPWORDS:
        words.pop()
    cand = " ".join(words).strip(" ,;:—-")
    if len(cand) < SMS_FACT_MIN:
        return ""  # too mangled to use; caller falls back
    return cand + "."

def usable_fact(rec):
    if not rec or rec.get("status") != "ok":
        return None
    fact = rec.get("specific_fact")
    if not fact or not str(fact).strip():
        return None
    return str(fact).strip()

def finalize(args):
    cfg = load_config(args.config)
    offer = cfg.get("offer", {})
    ctx = dict(
        agency=offer.get("agency_name","[agency]"),
        sender=offer.get("sender_first_name","[sender]"),
        cta_email=offer.get("cta_email","Worth a 20-min look?"),
        cta_sms=offer.get("cta_sms","Dec page = same-day quote. Interested?"),
    )

    web = {}
    if args.webpass and os.path.exists(args.webpass):
        with open(args.webpass, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            data = data.get("results", [])
        for rec in data:
            web[norm_domain(rec.get("domain",""))] = rec

    with open(args.base, encoding="utf-8-sig", errors="replace") as f:
        rows = list(csv.DictReader(f))

    branch_counts = Counter()
    web_hits = 0

    for r in rows:
        d = norm_domain(r.get("Website",""))
        fact = usable_fact(web.get(d))
        if fact:
            web_hits += 1
            r["pz_web_fact"] = fact

        base_ctx = dict(ctx,
            first_name=(r.get("First Name","") or "there").strip(),
            company=(r.get("Company Name","") or "your company").strip(),
            employees=(r.get("Employees","") or "").strip(),
            company_age=r.get("pz_company_age",""),
            trade=r.get("pz_trade","your trade"),
            state=r.get("pz_state_abbr",""),
            size_phrase=r.get("pz_size_phrase","a lean crew"),
            role=r.get("pz_role","CEO"),
            trade_pain=r.get("pz_pain_line",""),
            universal_hook=cfg.get("universal_hook",""),
            web_fact=(fact[0].lower()+fact[1:]) if fact else "",
            web_fact_short=shorten_fact(fact[0].lower()+fact[1:]) if fact else "",
        )
        fl = r.get("pz_funding_line","")
        if fl:
            m = re.match(r"(.+?)\s+\((.+)\)", fl)
            if m:
                base_ctx["funding_round"], base_ctx["funding_amount"] = m.group(1), m.group(2)

        # branch priority (email)
        if fact:
            branch = "web_fact"
        elif fl:
            branch = "funding"
        elif r.get("pz_tenure_bucket") == "new_in_role":
            branch = "new_in_role"
        elif r.get("pz_founder_flag") == "founder" and (r.get("pz_company_age") or "0").isdigit() and int(r.get("pz_company_age") or 0) >= 10:
            branch = "legacy"
        else:
            branch = "default"
        branch_counts[branch] += 1

        # SMS branch: a fact that won't shorten cleanly must not reach a text
        sms_branch = branch
        if branch == "web_fact" and not base_ctx["web_fact_short"]:
            sms_branch = ("funding" if fl
                          else "new_in_role" if r.get("pz_tenure_bucket") == "new_in_role"
                          else "default")

        r["pz_first_line_email"] = fmt(compose_tpl(cfg,"email",branch), **base_ctx)
        r["pz_sms_opener"]       = fmt(compose_tpl(cfg,"sms",sms_branch), **base_ctx)

    fields = list(rows[0].keys()) if rows else []
    out = os.path.join(args.out_dir, "enriched.csv")
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader(); w.writerows(rows)

    # report
    def dist(col):
        return dict(Counter((r.get(col,"") or "—") for r in rows))
    n = len(rows)
    rep = []
    rep.append(f"# Enrichment report\n\n**{n} leads** finalized -> `{out}`\n")
    rep.append(f"- Web facts merged: **{web_hits}/{n}** ({round(100*web_hits/n) if n else 0}%)")
    rep.append(f"- Rows with QA flags: **{sum(1 for r in rows if r.get('pz_qa_flags'))}**\n")
    rep.append("## Copy branch used (which hook each lead got)")
    for b,c in branch_counts.most_common():
        rep.append(f"- {b}: {c}")
    rep.append("\n## Segments")
    for label,col in [("Role","pz_role"),("Founder vs hired","pz_founder_flag"),
                      ("Tenure","pz_tenure_bucket"),("Group size","pz_group_size_bucket"),
                      ("Trade","pz_trade"),("Multi-state","pz_multistate_flag")]:
        rep.append(f"\n**{label}**")
        for k,v in sorted(dist(col).items(), key=lambda x:-x[1]):
            rep.append(f"- {k}: {v}")
    rep.append("\n## QA flags (review before sending)")
    flagged = [r for r in rows if r.get("pz_qa_flags")]
    if not flagged:
        rep.append("- none")
    else:
        for r in flagged[:50]:
            rep.append(f"- {r.get('First Name','?')} @ {r.get('Company Name','?')}: {r['pz_qa_flags']}")
        if len(flagged) > 50:
            rep.append(f"- ...and {len(flagged)-50} more")
    repfile = os.path.join(args.out_dir, "report.md")
    with open(repfile, "w", encoding="utf-8") as f:
        f.write("\n".join(rep) + "\n")

    print(json.dumps({
        "finalized_rows": n,
        "web_facts_merged": web_hits,
        "branches": dict(branch_counts),
        "enriched_csv": out,
        "report_md": repfile,
    }, indent=2))

# ------------------------------------------------------------------ export

# What the sender actually needs. Everything else is noise in the UI.
# pz_sms_opener is deliberately EXCLUDED from email-tool exports (wrong channel, TCPA).
SMARTLEAD_MAP = [
    ("email",                "Email Address"),
    ("first_name",           "First Name"),
    ("last_name",            "Last Name"),
    ("company_name",         "Company Name"),
    ("website",              "Website"),
    ("pz_first_line_email",  "pz_first_line_email"),
    ("pz_trade",             "pz_trade"),
    ("pz_pain_line",         "pz_pain_line"),
    ("pz_role",              "pz_role"),
    ("pz_state_abbr",        "pz_state_abbr"),
    ("pz_group_size_bucket", "pz_group_size_bucket"),
    ("pz_tenure_bucket",     "pz_tenure_bucket"),
    ("pz_founder_flag",      "pz_founder_flag"),
    ("pz_funding_line",      "pz_funding_line"),
]

def export(args):
    with open(args.enriched, encoding="utf-8-sig", errors="replace") as f:
        rows = list(csv.DictReader(f))

    out_rows, held = [], []
    for r in rows:
        flags = (r.get("pz_qa_flags","") or "")
        email = (r.get("Email Address","") or "").strip()
        reason = None
        if not email:
            reason = "no email address"
        elif "low accuracy" in flags and args.drop_flagged:
            reason = "low accuracy grade"
        elif not (r.get("pz_first_line_email","") or "").strip():
            reason = "no composed opener"
        if reason:
            held.append((r.get("First Name","?"), r.get("Company Name","?"), reason))
            continue
        out_rows.append({dst: (r.get(src,"") or "").strip() for dst, src in SMARTLEAD_MAP})

    os.makedirs(args.out_dir, exist_ok=True)
    out = os.path.join(args.out_dir, "smartlead.csv")
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=[d for d,_ in SMARTLEAD_MAP])
        w.writeheader(); w.writerows(out_rows)

    heldfile = ""
    if held:
        heldfile = os.path.join(args.out_dir, "held_back.csv")
        with open(heldfile, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["first_name","company","reason"]); w.writerows(held)

    print(json.dumps({
        "uploadable": len(out_rows),
        "held_back": len(held),
        "smartlead_csv": out,
        "held_back_csv": heldfile,
        "merge_tags": [f"{{{{{d}}}}}" for d,_ in SMARTLEAD_MAP if d.startswith("pz_")],
    }, indent=2))

# ------------------------------------------------------------------ cli

def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    ex = sub.add_parser("export")
    ex.add_argument("--enriched", required=True)
    ex.add_argument("--out-dir", required=True)
    ex.add_argument("--drop-flagged", action="store_true",
                    help="also hold back low-accuracy rows (default: keep them)")
    ex.set_defaults(func=export)

    d = sub.add_parser("derive")
    d.add_argument("--in", dest="infile", required=True)
    d.add_argument("--config", default="")
    d.add_argument("--out-dir", required=True)
    d.add_argument("--today", default="")
    d.set_defaults(func=derive)

    fz = sub.add_parser("finalize")
    fz.add_argument("--base", required=True)
    fz.add_argument("--webpass", default="")
    fz.add_argument("--config", default="")
    fz.add_argument("--out-dir", required=True)
    fz.set_defaults(func=finalize)

    args = ap.parse_args()
    args.func(args)

if __name__ == "__main__":
    main()
