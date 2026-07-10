# pz_* column reference

Every column the pipeline appends. `pz_first_line_email` and `pz_sms_opener` are the merge fields you send; the rest are for **segmentation** (routing leads into different sequences).

| Column | Meaning | Use |
|---|---|---|
| `pz_role` | CEO / CFO / CTO / COO / owner, inferred from title + job function | Route CFOs to a cost/ROI angle, CEOs/owners to a growth angle |
| `pz_founder_flag` | `founder` vs `hired_exec` (title, or job start ≈ founded year) | "You built this" voice vs "you inherited these policies" voice |
| `pz_tenure_bucket` | `new_in_role` (<12mo) / `establishing` (1–3yr) / `veteran` (3yr+) / `unknown` | New-in-role = best re-shop segment; give it its own sequence |
| `pz_company_age` | Years since Founded Year | Legacy auto-renew angle when ≥10 |
| `pz_size_phrase` | "a 27-person shop" / "a lean crew" | Drops into copy |
| `pz_group_size_bucket` | micro / small / mid / large / unknown | Premium tier + segmentation |
| `pz_trade` | Trade resolved from SIC/NAICS (or sub-industry) via config | Drives which pain line applies |
| `pz_state_abbr` | 2-letter state (person, else company) | State×trade pain lookup |
| `pz_multistate_flag` | `multistate` vs `single` (>1 location or person/company states differ) | Compliance angle |
| `pz_funding_line` | "Series A ($20M)" if a recent non-debt raise, else blank | Warmest hook; timing signal |
| `pz_pain_line` | The state×trade (or trade, or generic) pain sentence from config | The core of the argument |
| `pz_qa_flags` | "future job-start date", "low accuracy (C)", "no mobile", "no email" | **Review/hold before sending** |
| `pz_web_fact` | The specific per-company fact from the website pass (blank if miss) | Makes the opener unmistakably about them |
| `pz_first_line_email` | **Composed email opener** (merge field) | Send |
| `pz_sms_opener` | **Composed SMS opener** (merge field) | Send (opt-in only) |

## Copy branch priority (how the opener is chosen)
`web_fact` → `funding` → `new_in_role` → `legacy` (founder & age ≥10) → `default`.
Each branch has its own template in `config → compose.email` / `compose.sms`. The fallback guarantees every lead gets the best hook its data supports — nobody gets a blank or a broken sentence.

## Template placeholders (usable in config `compose` strings)
`{first_name} {company} {employees} {company_age} {trade} {state} {size_phrase} {role} {funding_round} {funding_amount} {web_fact} {web_fact_short} {trade_pain} {universal_hook} {agency} {sender} {cta_email} {cta_sms}`

Unknown or empty placeholders render as nothing (no crash), and whitespace is cleaned up — so a template stays grammatical even when a field is missing.
