# lead-personalizer

A Claude Code skill that turns a raw ZoomInfo (or similar) lead export into a **send-ready enriched CSV** with per-lead personalization for cold email and SMS.

Built for insurance/coverage outreach — the default config targets **contractor general liability** — but the engine is offer-agnostic: the campaign lives in a JSON config, not in the code.

## Why

Generic merge tags (`Hi {{first_name}}, companies in {{industry}} like yours…`) are personalization theater. High open rates with low replies is a body-copy problem, not a subject-line problem.

This skill does **structural** personalization: each lead is routed to a different *argument* — which pain, which product angle, which voice — based on what the data says about them. Copy stays as one template per segment and the data slots into the argument, so it holds up across a 600-lead send.

## Install

```
/plugin marketplace add efrainmeraz1011-hub/lead-personalizer
/plugin install lead-personalizer
```

Then invoke it in any Claude Code session:

```
/lead-personalizer
/lead-personalizer ~/Downloads/leads.csv
```

Or just ask in plain language — "personalize this ZoomInfo list" — and it triggers.

**Requirements:** Python 3 (stdlib only — no `pip install`). The research step uses Claude Code's subagents and WebFetch.

## How it works

Three steps, orchestrated by the skill.

**1. Derive** *(instant, deterministic)*
Runs a QA gate — dedupes by contact ID and email, flags low accuracy grades, catches bad data like future-dated job starts, marks who has no email or no mobile — then computes firmographic columns: role, founder vs hired exec, tenure bucket, company age, group-size bucket, trade resolved from SIC/NAICS, state, multi-state flag, and a recent-funding hook.

**2. Web pass** *(parallel research, optional)*
Dedupes to unique company domains (600 contacts is often only ~400 companies), then fans out subagents that visit each homepage and extract **one specific fact that could only be about that company** — their own positioning claim, a stat they cite, named customers, homepage news. Typical hit rate is 80–95%; sites that block bots fall through cleanly to firmographic hooks.

**3. Finalize** *(instant, deterministic)*
Merges the facts and composes the two send-ready merge fields, `pz_first_line_email` and `pz_sms_opener`.

### The fallback cascade

Every lead gets the best hook its data supports, in priority order:

| Branch | Fires when | Angle |
|---|---|---|
| `web_fact` | Website research found something | Their own claim, back at them |
| `funding` | Recent non-debt raise | Growth outran the coverage |
| `new_in_role` | Exec under 12 months | You inherited policies nobody re-quoted |
| `legacy` | Founder, company ≥10 years | A decade of auto-renewals |
| `default` | Nothing else | Trade pain + universal COI hook |

No lead ever gets a blank field or a broken sentence. If a researched fact won't shorten into a clean SMS clause, the SMS independently falls back to a non-fact template while the email still uses the full fact.

## Configuring a campaign

The engine (`scripts/enrich.py`) never changes. The campaign lives in `config/contractor-gl.json`:

- **`sic_to_trade` / `naics_to_trade`** — maps industry codes to a trade label (roofing, electrical, excavation…)
- **`trade_pain`** — one pain line per trade (roofers face non-renewals; excavators face utility strikes)
- **`state_trade_pain`** — state×trade overrides (NY Labor Law 240, FL roofing market, CA wildfire exclusions)
- **`compose`** — the copy templates for each branch, email and SMS
- **`offer`** — agency name, sender name, CTAs

**Before your first real run**, fill in `offer.agency_name` and `offer.sender_first_name` (shipped as `[AGENCY NAME]` / `[SENDER]` placeholders).

For a different offer, copy the config, swap the pain tables and templates, and point `--config` at the new file. Name local copies `*.local.json` — they're gitignored.

## Output

- **`enriched.csv`** — your list plus all `pz_*` columns. `pz_first_line_email` and `pz_sms_opener` are the merge fields you send; the rest (`pz_role`, `pz_trade`, `pz_group_size_bucket`, `pz_multistate_flag`, tenure, funding) exist so you can **split leads into separate sequences**.
- **`smartlead.csv`** — upload-ready. Only the columns a sender needs, with snake_case headers that become `{{merge_tags}}`. Unsendable rows are held back.
- **`held_back.csv`** — who was excluded and why (no email, no opener, low accuracy).
- **`report.md`** — web-fact hit rate, which hook each lead got, segment counts, and the QA-flag list to review before sending.

See `references/columns.md` for every column and the full merge-tag cheat sheet.

## Sending it (Smartlead, Instantly, GoJiberry, Lemlist)

Any tool that turns unrecognized CSV headers into custom variables works the same way. Upload `smartlead.csv`, map `email` / `first_name` / `last_name` / `company_name` to the built-in fields, and let the `pz_*` columns come through as custom variables.

Then your entire sequence body is one template:

```
{{pz_first_line_email}}

We place {{pz_trade}} contractors on GL specifically — most operators
your size find 15–20% in premium, or a gap their GC's auditor would flag.

Send your dec page and I'll have a number back to you in a day.
```

You write the email once. The first line is different for every lead. Because the pipeline's fallback cascade guarantees `pz_first_line_email` is never empty, you don't need sender-side fallback values for it.

Available merge tags: `{{pz_first_line_email}}` `{{pz_trade}}` `{{pz_pain_line}}` `{{pz_role}}` `{{pz_state_abbr}}` `{{pz_group_size_bucket}}` `{{pz_tenure_bucket}}` `{{pz_founder_flag}}` `{{pz_funding_line}}`

> `{{pz_funding_line}}` is intentionally blank for most leads. Never put it in the body of a shared template — use it as a **filter** to build a funded-leads campaign instead.

## Guardrails

- **SMS is not a cold channel.** Cold-texting purchased mobile numbers is a TCPA problem in the US — marketing texts require prior express written consent, and penalties are per-message. Use `pz_sms_opener` only for leads who already opted in or replied by email.
- **Opens are a weak metric.** Apple Mail privacy inflates them. Manage to reply rate.
- **Don't scrape LinkedIn at scale.** ToS/ban risk and noisy output. The website pass plus firmographics gets most of the lift; reserve LinkedIn-depth work for a hand-picked top tier, done manually.
- **Review `pz_qa_flags` before sending.** Rows flagged for a future job-start date or low accuracy should be checked or held.
- The run report names anything the pipeline *couldn't* personalize. Never treat a list as fully covered when the web pass had misses.

## Data hygiene

**Never commit lead data.** `.gitignore` excludes `*.csv`, enriched output, and `webpass.json`. Write campaign runs to a directory outside this repo (e.g. `~/campaign-runs/<client>-<date>/`).

## License

MIT
