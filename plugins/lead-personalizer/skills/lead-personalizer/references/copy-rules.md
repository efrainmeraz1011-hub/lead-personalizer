# Copy rules — the contract for using `pz_*` fields

**Read this before writing or editing any campaign copy, whether by hand or with an AI.**
Every rule below exists because breaking it sends a broken email to a real prospect.

---

## Rule 0: there are TWO brace systems. Do not mix them.

| Where | Syntax | Example | Resolved by |
|---|---|---|---|
| **Config templates** (`config/*.json` → `compose`) | single brace | `{first_name}` | `enrich.py`, at build time |
| **Sending tool** (Smartlead, Instantly, Lemlist) | double brace | `{{pz_first_line_email}}` | the sender, at send time |

A `{{double}}` tag inside a config template will render literally as `{{...}}` in the CSV. A `{single}` brace in Smartlead means nothing. This is the single most common mistake.

---

## Rule 1: only use ALWAYS-populated fields in a shared body

Measured across a real 56-lead run. A field at 96% is **not** safe — on a 600-lead list that's ~24 people reading a sentence with a hole in it.

### ✅ ALWAYS populated (100%) — safe in a shared template

| Field | Example value | Grammatical form |
|---|---|---|
| `pz_first_line_email` | *"Mike — 17 years in, most roofing…"* | **Complete paragraph.** Stands alone. |
| `pz_sms_opener` | *"Mike - Efrain w/ …"* | Complete SMS. Stands alone. |
| `pz_trade` | `roofing & siding`, `software` | bare lowercase noun → use as adjective |
| `pz_pain_line` | *"underground utility strikes and the exclusions carriers slip into the renewal"* | **lowercase fragment**, not a sentence |
| `pz_size_phrase` | `a 14-person shop` | indefinite noun phrase (already has "a") |
| `pz_role` | `CEO`, `CFO`, `owner` | **mixed case** — see Rule 3 |
| `pz_founder_flag` | `founder` / `hired_exec` | enum — segmentation only |
| `pz_tenure_bucket` | `new_in_role` / `establishing` / `veteran` / `unknown` | enum — segmentation only |
| `pz_group_size_bucket` | `small (10-49)` | enum — segmentation only |
| `pz_multistate_flag` | `multistate` / `single` | enum — segmentation only |

### ⚠️ SOMETIMES BLANK — never in a shared body; use as a **filter**

| Field | Fill rate | Why it's blank | Correct use |
|---|---|---|---|
| `pz_funding_line` | **20%** | most companies haven't raised | Filter → build a separate "recently funded" campaign |
| `pz_web_fact` | 95% | site blocked the fetch | Already baked into `pz_first_line_email`. Don't re-use it. |
| `pz_state_abbr` | 96% | missing state in source | Filter (e.g. NY-only campaign), never in a body |
| `pz_company_age` | 98% | missing Founded Year | Filter, never in a body |
| `pz_qa_flags` | 25% | only flagged rows | **Internal only.** Never send. |

---

## Rule 2: fields are fragments, not sentences. Respect the grammar.

Each field has a shape. Dropping it into the wrong slot produces garbage.

**`pz_pain_line`** is a lowercase noun-phrase fragment. It needs a lead-in.
- ✅ `…that usually means {pz_pain_line}.`
- ✅ `…are dealing with {pz_pain_line}.`
- ❌ `{pz_pain_line}. We can help.` → *"underground utility strikes and the exclusions carriers slip into the renewal. We can help."* — starts lowercase mid-nowhere.

**`pz_size_phrase`** already contains its article ("a 14-person shop").
- ✅ `operators running {pz_size_phrase}`
- ❌ `a {pz_size_phrase}` → *"a a 14-person shop"*

**`pz_trade`** is a bare lowercase noun used adjectivally.
- ✅ `most {pz_trade} operators`
- ❌ `You work in {pz_trade}.` → *"You work in roofing & siding."* Technically fine, but flat and obviously templated.

**`pz_company_age`** is a bare number (`17`), not "17 years".
- ✅ `{pz_company_age} years in,`

---

## Rule 3: `pz_role` is mixed-case. Never put it sentence-initial.

Values are `CEO`, `CFO`, `CTO`, `COO`, and **`owner`** (lowercase).

- ✅ `new {pz_role}s usually inherit…` → "new CFOs…", "new owners…"
- ❌ `{pz_role}s at your stage…` → renders "owners at your stage…" for some, "CEOs…" for others — inconsistent capitalization at the start of a sentence.

If you need it capitalized at the start, restructure the sentence instead.

---

## Rule 4: don't stack merge fields, and never repeat the name

`pz_first_line_email` **already contains the first name and the pain line.** Adding more fields after it produces redundant, obviously-robotic copy.

❌ Wrong:
```
{{pz_first_line_email}}

Hi {{first_name}}, as a {{pz_role}} at {{pz_size_phrase}} dealing with
{{pz_pain_line}}, you probably...
```
Renders: name twice, pain line twice, reads like a mail merge exploded.

✅ Right — opener carries the personalization, body is generic and human:
```
{{pz_first_line_email}}

We place {{pz_trade}} contractors on GL specifically — most operators
your size find 15–20% in premium, or a gap their GC's auditor would flag.

Send your dec page and I'll have a number back to you in a day.
```

**One personalized element per email.** The opener is it.

---

## Rule 5: segment with enums, don't write around them

`pz_role`, `pz_founder_flag`, `pz_tenure_bucket`, `pz_group_size_bucket`, `pz_multistate_flag` are **filters**, not merge tags. Instead of writing one email that hedges across every audience, build separate campaigns:

| Filter | Campaign angle |
|---|---|
| `pz_role = CFO` | cost, audit exposure, premium benchmarking |
| `pz_role = CEO`/`owner` | growth, crews, bigger jobs, bonding capacity |
| `pz_founder_flag = founder` | "you built this" — they chose the policy |
| `pz_founder_flag = hired_exec` | "you inherited this" — no ego cost in re-shopping |
| `pz_tenure_bucket = new_in_role` | highest-intent segment; they re-shop in year one |
| `pz_funding_line` non-empty | post-raise coverage gap |
| `pz_multistate_flag = multistate` | multi-state compliance headache |

---

## Rule 6: writing a NEW branch template (editing the config)

Templates live in `config/<campaign>.json` under `compose.email` and `compose.sms`, one per branch: `web_fact`, `funding`, `new_in_role`, `legacy`, `default`.

Placeholders available inside config templates (single brace):

```
{first_name} {company} {employees} {company_age} {trade} {state}
{size_phrase} {role} {funding_round} {funding_amount}
{web_fact} {web_fact_short} {trade_pain} {universal_hook}
{agency} {sender} {cta_email} {cta_sms}
```

Guarantees the engine gives you:
- **Unknown or empty placeholders render as empty string** — never a crash, never a literal `{trade}` in output.
- Whitespace and stray punctuation are collapsed afterward, so a missing field won't leave `" ,"` or a double space.
- **But it will still leave a grammatical hole.** `"congrats on the {funding_round}"` with no round renders `"congrats on the"`. So only use `{funding_round}`/`{funding_amount}` inside the `funding` branch, `{web_fact}` inside `web_fact`, etc. **Each branch only fires when its data exists — that's the guarantee. Don't reach across branches.**

Branch → data guaranteed present:

| Branch | Guaranteed | Do NOT use |
|---|---|---|
| `web_fact` | `{web_fact}` | `{funding_round}` |
| `funding` | `{funding_round}`, `{funding_amount}` | `{web_fact}` |
| `new_in_role` | `{role}` | `{funding_*}`, `{web_fact}` |
| `legacy` | `{company_age}` (≥10) | `{funding_*}`, `{web_fact}` |
| `default` | `{trade}`, `{trade_pain}`, `{size_phrase}` | all of the above |

`{first_name}`, `{company}`, `{trade}`, `{trade_pain}`, `{size_phrase}`, `{role}`, `{agency}`, `{sender}` are safe in **every** branch.

---

## Rule 7: SMS is a separate channel with a legal constraint

`pz_sms_opener` is generated but **excluded from `smartlead.csv` on purpose**. Cold-texting a purchased mobile number is a TCPA violation in the US — marketing texts require prior express written consent, and statutory damages run **per message**. Use the SMS field only for leads who opted in or already replied by email.

---

## Quick checklist before you send

- [ ] Body uses only ALWAYS-populated fields (or just `{{pz_first_line_email}}`)
- [ ] No `{{pz_funding_line}}`, `{{pz_company_age}}`, or `{{pz_state_abbr}}` in shared copy
- [ ] Name appears once (inside the opener), not again in the body
- [ ] `{{pz_qa_flags}}` and `{{pz_sms_opener}}` are nowhere in the email
- [ ] Reviewed `held_back.csv` — you know who was excluded and why
- [ ] Spot-checked 5 rendered openers across different branches, not just the first row
