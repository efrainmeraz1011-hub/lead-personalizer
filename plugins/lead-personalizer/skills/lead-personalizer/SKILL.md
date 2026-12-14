---
name: "lead-personalizer"
description: Turn a raw ZoomInfo (or similar) CSV export into a send-ready enriched CSV with per-lead personalization columns for cold email and SMS — built for insurance/coverage campaigns (contractor general liability by default). Derives firmographic hooks (role, founder vs hired, tenure, funding, group size, trade from SIC/NAICS, multi-state, company age), runs a live company-website research pass for a specific per-company fact, and composes a ready-to-merge first line for email + an SMS opener with a full fallback cascade so no lead is ever blank. Also runs a QA gate (dedupe, accuracy grading, bad-date flags). Use when the user has a lead list / ZoomInfo export / prospect CSV to personalize, wants better email or SMS personalization, mentions low reply rates from generic copy, or is prepping a coverage/GL/insurance outreach campaign.
triggers:
  - personalize this list
  - zoominfo csv
  - lead list
  - enrich leads
  - cold email personalization
  - sms personalization
  - coverage campaign
  - general liability campaign
  - contractor list
  - improve reply rate
metadata:
  version: 1.0.0
  category: marketing
  owner: Perspicality
---

# Lead Personalizer

Turns a raw lead export into a send-ready enriched CSV. The personalization is **structural** — each lead is routed to the right argument (which pain, which product angle, which voice) using the columns already in the file plus one researched fact per company. Copy stays as one template per segment; the data slots into the argument, so it survives a 600-lead send.

## Writing or editing campaign copy — READ FIRST

**Before writing, editing, or reviewing ANY campaign copy — email body, SMS, subject line, or a `compose` template in the config — read `references/copy-rules.md` in full.** This applies whether a human or an AI is drafting.

It is the contract for the `pz_*` fields. The four rules that break real sends if ignored:
1. Config templates use `{single}` braces (resolved by `enrich.py`); sending tools use `{{double}}` braces (resolved by Smartlead). Mixing them silently produces literal `{{...}}` in emails.
2. Only ALWAYS-populated fields belong in a shared body. `pz_funding_line` is populated **20%** of the time; `pz_company_age` 98% — both leave grammatical holes in a shared template. They are **filters**, not merge tags.
3. `pz_pain_line` is a lowercase sentence *fragment*, `pz_size_phrase` already contains its article, `pz_role` is mixed-case (`CEO` but `owner`). Each needs a specific grammatical slot.
4. `pz_first_line_email` already contains the name and the pain line. **One personalized element per email** — don't stack fields after it.

## What you need before running
1. **The CSV** — a ZoomInfo person export (or anything with First Name, Job Title, Company Name, Website, Employees, Founded Year, SIC/NAICS, state, funding columns). The script is tolerant of missing columns.
2. **A config** — the campaign definition. Default is `config/contractor-gl.json` (contractor general liability). **Before the first real run, open it and fill in `offer.agency_name`, `offer.sender_first_name`, and review the pain lines.** Copy it to a new file per campaign/client rather than editing the default in place.

If the offer isn't contractor GL, copy the config, swap the `trade_pain` / `state_trade_pain` tables and the `compose` templates for the new offer, and point `--config` at the new file. The script never changes — only the config does.

## Pipeline (run these in order)

All commands below are relative to this skill's base directory (printed as "Base directory for this skill" when the skill loads). `cd` there first — the path differs between a personal install (`~/.claude/skills/...`) and a plugin install, so never hardcode it.

Set `OUT` to a working dir **outside the skill folder**, e.g. `OUT=~/campaign-runs/<client>-<date>`. Never write lead data into the skill directory; it is a git repo.

### Step 1 — derive (deterministic, instant)
```bash
python3 scripts/enrich.py derive \
  --in "/path/to/leads.csv" \
  --config config/contractor-gl.json \
  --out-dir "$OUT"
```
Writes `$OUT/base.csv` (all `pz_*` firmographic columns filled) and `$OUT/domains.txt` (unique company domains). Prints a JSON summary: rows kept, duplicates dropped, unique domains, flagged rows. Add `--today YYYY-MM-DD` to make tenure/funding recency deterministic (otherwise uses today).

### Step 2 — web pass (research, parallel)
Read `$OUT/domains.txt`. Split the domains into batches of ~14 and spawn one `general-purpose` subagent per batch **in a single message** so they run concurrently. Give each agent this exact instruction, substituting its domain list:

> For EACH domain, WebFetch `https://<domain>` and extract personalization facts for a cold email to that company's CEO/CFO. Return ONLY a JSON array; one object per domain with keys: `domain`, `status` ("ok"|"failed"), `what_they_do`, `sells_to`, `named_customers` (array), `specific_fact` (the single most distinctive, campaign-usable fact — a positioning claim, a cited stat, a named product, homepage news; specific enough it could ONLY be this company; null if nothing distinctive), `growth_signal`. If a fetch fails/redirects, retry once without `www` or with the redirect URL, else mark "failed" and move on. Never invent facts — null beats generic.

Collect every agent's JSON array, concatenate into one array, and save as `$OUT/webpass.json`. Expect ~80–95% "ok" — some sites block bots or are JS-only; those correctly fall through to firmographic hooks in step 3. For a quick run with no research, skip this step and pass no `--webpass` in step 3 (every lead uses firmographic hooks).

### Step 3 — finalize (deterministic, instant)
```bash
python3 scripts/enrich.py finalize \
  --base "$OUT/base.csv" \
  --webpass "$OUT/webpass.json" \
  --config config/contractor-gl.json \
  --out-dir "$OUT"
```
Writes `$OUT/enriched.csv` (adds `pz_web_fact`, `pz_first_line_email`, `pz_sms_opener`) and `$OUT/report.md` (web-fact hit rate, which copy branch each lead got, segment counts, and the QA-flag list to review before sending).

### Step 4 — export for the sending tool (deterministic, instant)
```bash
python3 scripts/enrich.py export \
  --enriched "$OUT/enriched.csv" \
  --out-dir "$OUT" [--drop-flagged]
```
Writes `$OUT/smartlead.csv` — only the columns a sender needs, with snake_case headers that become `{{merge_tags}}` on upload. **Rows with no email address, no composed opener, (and with `--drop-flagged`, low accuracy grades) are held back** into `$OUT/held_back.csv` with a reason, so nothing broken gets sent. `pz_sms_opener` is deliberately excluded from this export — it's an email tool, and cold SMS is a TCPA problem.

Works for Smartlead, Instantly, GoJiberry, Lemlist — any tool that turns unrecognized CSV headers into custom variables.

## After the run
- Deliver `enriched.csv` (full) and `smartlead.csv` (upload-ready), and surface `report.md`'s headline numbers (hit rate, branch mix, flag count) plus how many rows were held back and why.
- The send-ready merge fields are `pz_first_line_email` and `pz_sms_opener`. Everything else (`pz_role`, `pz_trade`, `pz_group_size_bucket`, `pz_multistate_flag`, funding, tenure) is for **segmenting into separate sequences** — a CFO/cost angle vs a CEO/growth angle, new-in-role vs legacy, funded vs not.
- **Review `pz_qa_flags` before sending.** Rows flagged "future job-start date" or "low accuracy" should be checked or held; "no mobile" rows are email-only.

## Guardrails (state these to the user, don't skip)
- **SMS is not a cold channel.** Cold-texting purchased mobile numbers is a TCPA problem in the US (marketing texts need prior express written consent; penalties are per-message). Use `pz_sms_opener` only for leads who already opted in or replied via email.
- **Opens are a weak metric** (Apple Mail privacy inflates them). Optimize for reply rate.
- **Don't scrape LinkedIn at scale** — ToS/ban risk and noisy. The website pass + firmographics get most of the lift; reserve any LinkedIn-depth work for a hand-picked top tier, done manually.
- `report.md` names anything the run couldn't personalize — never present a list as fully covered when the web pass had misses.

## Files
- `scripts/enrich.py` — the engine (derive / finalize / export). No edits needed here.
- `config/contractor-gl.json` — the contractor-GL campaign. Copy + edit per offer.
- `references/copy-rules.md` — **the contract for using `pz_*` fields in copy. Read before writing any copy.**
- `references/columns.md` — what every `pz_*` column means and the merge-tag cheat sheet.
