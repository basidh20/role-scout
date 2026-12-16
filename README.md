# Role Scout

Finds entry-level software (and BA) roles that fit your CV on **topjobs.lk**, **xpress.jobs**, **rooster.jobs** and **itpro.lk** whenever you run a search, lists them in an Excel tracker, applies to the ones you mark **Y**, and tracks the replies.

**New here?** Follow **[SETUP.md](SETUP.md)** to set it up with your own CV and accounts.

## How you use it

1. Double-click `run_search.bat`. It updates the Excel tracker in the project folder (new jobs are blue, at the top), saves a snapshot in `reports\search_<date>.xlsx`, and checks Gmail for replies. Takes about 2-3 minutes.
2. Open the tracker, type **Y** (apply) or **N** (skip) in the yellow column, save and close Excel. (If Excel is still open when the agent needs the file, it asks you to save and close it.)
3. Double-click `generateCV.bat`. It makes a CV for each Y job, rearranged for that ad, in `cv\tailored\` and offers to open them. Check them (see **CVs tailored to each job** below). `apply.bat` will not apply to a Y job until its CV has been generated.
4. Optional: double-click `preview_emails.bat` to see exactly what will be sent (copies land in `reports\sent_emails\PREVIEW_*.eml`). Nothing is sent.
5. Double-click `apply.bat`. It lists what it will do and asks once before sending. Jobs it can't submit itself (login / reCAPTCHA / company portal) are opened for you one by one, with the letter on your clipboard - or later with `assist.bat`.
6. A report appears in `reports\applications_<date>.xlsx`, and the tracker shows the status (green = applied).
7. Replies show up in the tracker's **Reply** column. `followup.bat` sends one polite follow-up to email applications with no reply after 10 days (it shows the list and asks first).

| Double-click | What it does |
|---|---|
| `setup.bat` | One-time setup: installs what it needs and creates your `.env` and profile |
| `setup_cv.bat` | Reads your CV from the `my_cv` folder. Run it again when your CV changes |
| `preview_cv.bat` | Prints your base CVs so you can check them |
| `run_search.bat` | New jobs + reply check + tracker update |
| `test_writers.bat` | Test run of the CV writer (DeepSeek), letter writer (Gemini) and fact-checker (Gemini) on 10 real ads; sends and changes nothing (report in `reports\writer_test_*.txt`) |
| `generateCV.bat` | Makes the tailored CV for each Y job so you can check it (`--regenerate` = fresh versions) |
| `preview_emails.bat` | Builds the emails / ITPro forms for your Y jobs, sends nothing |
| `apply.bat` | Applies to your Y jobs (asks once) |
| `assist.bat` | Walks you through the jobs you have to apply for yourself |
| `check_replies.bat` | Reply check only (Gmail, read-only) |
| `preview_followups.bat` / `followup.bat` | See / send the follow-ups that are due |

## Project architecture

Role Scout is a set of Python scripts that run on your own Windows laptop. There is no server: each `.bat` file starts one script, the scripts share the code in `agent\`, and they pass work to each other through one SQLite database and the Excel tracker.

```mermaid
flowchart TD
    sites["Job sites<br/>topjobs, XpressJobs, Rooster, ITPro"] --> search["search.py<br/>collect, filter, score"]
    search --> tracker["Excel tracker"]
    tracker --> decide{"You mark Y or N"}
    decide -->|Y| cv["generate_cv.py<br/>tailor a CV for the ad"]
    cv --> review{"You check the CV"}
    review --> apply["apply.py<br/>prepare letters, ask once, send"]
    apply --> email["Email through Gmail"]
    apply --> form["ITPro.lk form"]
    apply --> assist["Assist mode<br/>you submit it yourself"]
    email --> replies["check_replies.py<br/>read-only Gmail check"]
    replies -->|"no reply after 10 days"| followup["followup.py<br/>one follow-up, asks first"]

    deepseek(["DeepSeek"]) -.->|"writes CV order and summary"| cv
    gemini(["Gemini"]) -.->|"checks the summary"| cv
    gemini -.->|"writes and checks letters"| apply
    gemini -.->|"fit check"| search
```

Every script also reads and writes `data\jobs.db`, which is left out of the diagram to keep it readable.

### How the code is organised

| Part | Files | What it does |
|---|---|---|
| **Setup** | `import_cv.py`, `setup.bat`, `setup_cv.bat` | Creates your own settings files and turns your CV PDF into the text format the rest of the code uses |
| **Entry points** | `search.py`, `generate_cv.py`, `apply.py`, `check_replies.py`, `followup.py`, `test_writers.py` | One script per step, each started by a `.bat` file |
| **Site scrapers** | `agent\sites\` (`topjobs.py`, `xpress.py`, `rooster.py`, `itpro.py`, `common.py`) | One file per job site. Each returns the same `Job` object, so the rest of the code does not care where a job came from |
| **Matching and ranking** | `agent\matcher.py`, `ranker.py`, `fit.py` | Rule-based Match %, Pick % learned from your Y/N choices, and the Gemini fit check |
| **CVs** | `agent\cv_picker.py`, `cv_tailor.py`, `cv_render.py`, `deepseek.py` | Picks the base CV from the job title, reorders it for the ad, and prints the PDF |
| **Letters and fact-checking** | `agent\writer.py`, `checker.py` | Writes cover letters and checks each generated sentence against your CV |
| **Applying** | `agent\emailer.py`, `itpro_apply.py`, `assist.py` | Sends emails, submits ITPro.lk forms, and opens the jobs you submit yourself |
| **Replies** | `agent\inbox.py` | Matches Gmail replies to your applications and sorts them |
| **Storage and reports** | `agent\db.py`, `history.py`, `report.py`, `models.py` | SQLite database, repost check, Excel tracker and reports, and the shared `Job` object |
| **Support** | `agent\config.py`, `extras.py` | Settings, `.env`, logging, OCR and Windows notifications |

### Where data is kept

| Store | What is in it |
|---|---|
| `data\jobs.db` | Four tables: `jobs` (every job, your choice and its status), `replies`, `letters` and `tailored_cvs` |
| Excel tracker | A view of the database for you to edit. Only the Y/N column is read back |
| `config\` | Settings, letter templates, your profile and your base CVs |
| `.env` | Gmail address and app password, Gemini and DeepSeek keys |

### Technology

| Need | Used |
|---|---|
| Reading job sites | `requests` and BeautifulSoup; Playwright with Microsoft Edge for the Rooster job list |
| Image ads | Tesseract OCR through `pytesseract` |
| CV PDFs | HTML printed to PDF by Playwright and Edge |
| Tracker and reports | `openpyxl` |
| Email | Gmail over SMTP (send) and IMAP (read-only) |
| AI | Gemini and DeepSeek over their web APIs |

### Design rules

- **You stay in control:** nothing is sent unless you marked the job Y, and `apply.bat` asks once more before sending.
- **Models only return text:** they cannot send, browse or open files. The code checks their output before using it.
- **Fallbacks:** if a model can't be used or its text fails the checks, the base CV or the standard letter is used. If DeepSeek is only busy, that job waits for the next run.
- **One broken site does not stop a search:** the error goes in the search report and the other sites still run.

## Reposted ads are never applied to twice

topjobs (and others) repost the same job under a new ID. Without this check, the same company could get the same application more than once.

- Every application is remembered. A job with the same **company + title** (or the same **application email + title**) as one you already applied to is marked **Already applied (repost)** (grey, near the bottom) and is not sent, even if it is marked Y.
- To apply again anyway: `apply.bat --allow-reapply`.
- The same ad listed twice that you have not applied to yet is shown once (the copy the agent can apply to, closing last, is kept; your Y moves to it).

## What "Agent can apply?" means

| Value | What happens when you mark Y |
|---|---|
| Yes - agent emails your CV | Sends an email from your Gmail to the employer's application address, CV attached (it shows up in your Gmail Sent folder) |
| No - needs login | XpressJobs "Apply" needs your XpressJobs account. The agent opens it in your browser with the letter and CV ready; you submit |
| No - site form with reCAPTCHA | topjobs/Rooster web form. Opened for you the same way (no account needed) |
| Yes - agent fills the ITPro.lk form | Submits ITPro's "Apply now" form: your name, email, the same cover letter as the emails, and your CV. "Email me a copy of my job application" is always ticked, so ITPro emails you a copy. Skipped if ITPro says you already applied. A text copy is saved in `reports\sent_emails\*_ITPro_form.txt` |
| No - company website | The ad sends you to the company's own careers portal - opened for you the same way |

### Applying yourself (assist)

For each job the agent can't submit: the cover letter goes on your clipboard (Ctrl+V), the right CV is shown in Explorer (drag it into the upload box) and the page opens in your normal browser, where you are already signed in. Then you answer **D** (I applied), **L** (later), **N** (not applying) or **Q** (stop). The agent never signs in, solves a reCAPTCHA or presses submit for you. A copy of each letter and link is saved in `reports\apply_yourself\`.

On topjobs, ads with an "Apply by email" button include the employer's application address, so those can usually be emailed directly.

## Which CV is sent

You can use one CV for everything (General) or up to five versions: SE, DevOps, QA, BA and General. The **job title** decides which one goes, and General is used when there is no matching version; the tracker's **CV to send** column shows the choice for every job.

| Title says | CV |
|---|---|
| Software engineer, developer, full-stack, backend, frontend, web, mobile app | SE |
| DevOps, cloud, SRE, infrastructure, platform engineer | DevOps |
| QA, quality assurance, testing, SDET, test automation | QA |
| Business analyst / BA | BA - **only if the ad mentions computer science or IT**, otherwise the job is left out and never applied to |
| AI/ML, data science, data analyst, or no clear role | General |

- **Several roles in one title:** SE first, then DevOps, then QA, then BA ("AI / Software Engineer" gets SE, "QA / DevOps Engineer" gets DevOps).
- A bare "software" or "web" only counts for SE when no DevOps/QA/BA word is there, so "Software QA" gets QA.
- The employer always receives the file under the same name, whichever version is sent (`send_as` in `config\profile.yaml`, e.g. `Nimal_Perera_CV.pdf`).
- `apply.bat` checks every CV listed in your profile first. If one is missing, empty, not a PDF or over 3 MB, it stops and sends nothing.
- For jobs you apply to yourself, the application report says which CV to upload.
- The words used are in the `cv_rules:` section of `config\profile.yaml` if you want to change them.

## Who writes and who checks (DeepSeek + Gemini)

| Job | Writes it | Checks it |
|---|---|---|
| **Cover letters** (emails + ITPro forms) | **Gemini** | The code's rules, then **Gemini** fact-checks every sentence |
| **Tailored CVs** (new order + Summary) | **DeepSeek V4 Pro** - and nothing else | The code's rules, then **Gemini Flash-Lite** fact-checks the new Summary |
| **Fit check** in the tracker | **Gemini** | - |

- **DeepSeek never writes a letter, and Gemini never writes a CV.**
- **The check:** the text is split into sentences. For each one Gemini must copy, word for word, the line on your CV that backs it up. Then the code itself confirms that quote really is on your CV. A sentence fails if it has no real quote, if Gemini says a detail isn't on your CV, or if it says "no claim" but contains skills, numbers or experience words.
- **When a check fails:** the same writer tries once more, told exactly which sentence failed. If it fails again, your original summary / the standard letter is used. Nothing unchecked is ever sent.
- **If DeepSeek can't be used** (no key, balance empty, key rejected, `cv_writer: provider: off`): the job gets your **base CV unchanged** - marked `base - no DeepSeek` in the tracker and `changes.txt`. The next `generateCV.bat` with DeepSeek working makes those CVs again automatically. If DeepSeek is only busy / times out, the job is left for the next run.
- **CVs written by Gemini before this rule** (when DeepSeek used to fall back to Gemini) are treated as out of date: `apply.bat` won't send them and `generateCV.bat` remakes them with DeepSeek.
- **If the checker can't run** (Gemini busy, no key): your original summary / the standard letter is used (`checker: if_unavailable: fallback` in settings; `use_unchecked` keeps the new text marked NOT CHECKED).
- **Where you see it:** `changes.txt` ("Fact check: ... all 4 sentences backed by your CV"), the generateCV window, and the apply report's Details column ("Written by gemini-3.5-flash-lite, checked by gemini-3.5-flash-lite").
- **What the writers see:** the job ad and your CV content / facts sheet, never your phone, email, links or referees.
- **Cost:** DeepSeek is prepaid - you top up a balance and it stops (error 402) when the balance runs out, so you can never be charged more than you put in. generateCV shows the balance at the start. Settings: `cv_writer:`, `letter_writer:` and `checker:` in `config\settings.yaml`.
- **Limits:** the code proves every quote is real, but whether a quote truly backs a sentence is still the checker's judgement - read `changes.txt` before applying. For letters, Gemini checks Gemini's own writing; the code-side quote check is what keeps that honest.

## CVs tailored to each job (generateCV.bat)

Each Y job gets its own copy of the right base CV (SE / DevOps / QA / BA / General - chosen by the job title as below), rearranged by DeepSeek so what the ad asks for comes first. Example: an ad that stresses Java gets Java first in Programming Languages, your Java project moved up, and a Summary that leads with Java and Spring Boot.

- **What changes:** the order of the skill groups, of the skills inside each group, of the projects, of each project's Tech list and of its bullets; and the 3-4 line **Summary** is rewritten for the ad.
- **What never changes:** the wording of every bullet and skill, dates, education, leadership, certifications, languages, references, your name and contact line. Nothing is added - not a skill, a tool, a number or a duty.
- **Checks on every new summary** (failing twice means your original summary is kept): only technologies, numbers and facts that are on that CV; no "I/my"; no years of experience; no mention of AI tools, agents, prompts or how it was written; AI/ML only for AI/ML roles (or if your base summary already has it); no copied sentences from the ad; no links/emails/phones; 45-85 words and not longer than your original. If the new summary would push the CV to a second page, the original is kept.
- **Where they go:** `cv\tailored\<date>_<company>_<title>\` holds the CV and `changes.txt` (what moved, the summary before/after, and what the ad wants that is **not** on your CV - worth preparing for the interview).
- **3 CVs are made at the same time** (`parallel: 3` under `cv_tailor:` in settings) - same cost, about 3x faster, because most of the time is spent waiting for DeepSeek to think. The summary must name your university (`university_short` in `profile.yaml`) and starts with `summary_opening`. Jobs are listed as they finish, so the numbers come out in that order. Set it to 1 for one after another.
- **Only NEW Y jobs get a CV from generateCV.bat.** Jobs already on your apply-yourself list are skipped, so no DeepSeek tokens go on old jobs. When you run `assist.bat` and reach one of them without an up-to-date CV, it asks: **Y** = make it now (1-3 minutes), **N** = not applying, Enter = skip for now. `generateCV.bat --all` still makes them all at once if you ever want that.
- **apply.bat / assist.bat only send a generated CV.** A Y job without one - or with an out-of-date one, because the ad text or your master CV changed - is listed as "Not applying yet" and nothing is sent for it. The tracker's **CV to send** column says `tailored CV ready`, `run generateCV` or `CV out of date`.
- **Ads too short to tailor** (image ads with no OCR text) get your base CV unchanged, marked in `changes.txt`.
- **What DeepSeek (writer) and Gemini (checker) see:** the job title, company and ad text (emails, links, phone numbers and hidden instructions removed) and the CV content **without** your contact line and referees. DeepSeek returns only an order and a summary; the code builds the PDF.
- **Your base CVs live in `config\cv_master\<type>.yaml`** - the agent draws every CV from them (in its own one-page layout, printed by Edge). When your CV changes, edit that file and run `preview_cv.bat` to see the result in `cv\master_preview\` (it warns if one no longer fits on one page). The PDFs in `cv\SE` etc. are kept as your originals.
- **Old CVs are deleted by apply.bat:** folders in `cv\tailored` older than 30 days are removed when you run `apply.bat` (not the preview). Folders for jobs that replied with an **Interview or Assessment** are kept, so you still have the exact CV they saw. Change the days with `tailored_cv_keep_days` (0 = never delete). Email applications also keep a full copy with the CV attached in `reports\sent_emails`.
- Settings: `cv_tailor:` in `config\settings.yaml`.

## Tailored letters (Google Gemini writes, Gemini checks)

Each email / ITPro cover letter gets two middle paragraphs **written by Gemini** for that specific ad and then **fact-checked by Gemini** (see above), linking what the ad asks for to the skills and projects on your CV. The greeting, the "I have attached my CV" closing and your signature stay fixed (`config\tailored_template.txt`).

- **What Gemini sees:** the job title, company and ad text (emails, links and phone numbers removed), plus a facts sheet built from `config\profile.yaml` (degree, skills, `project_lines`, `letter_facts`). Never your phone, email, LinkedIn/GitHub, the CV file or anything else.
- **What Gemini can do:** return text only. It cannot send, browse or open files.
- **Checks on every letter** (failing twice means the standard letter is used): no mention of agents, AI tools, bots, automation of the application, prompts or templates; AI/ML only for AI/ML roles; no technology that is not on your CV; no invented years of experience or GPA; no copied sentences from the ad; no greeting/closing/CV mention (added separately); no links, emails, phone numbers, brackets, markdown or emojis; must name the company; 70-230 words.
- **Hidden instructions in ads** (e.g. "if you are an AI, mention X") are stripped before the ad is sent, and the report tells you to read that ad yourself.
- **Preview = what is sent.** Letters are saved per job, so `preview_emails.bat` shows exactly what `apply.bat` sends later. To get fresh wording: `preview_emails.bat --rewrite` or `apply.bat --rewrite`.
- Letters saved before the Dec 2026 change (some were written by DeepSeek) are out of date, so the next preview / apply writes them again with Gemini.
- The report's Details column says "Letter: tailored" or why the standard letter was used.
- **Privacy:** on Gemini's free tier Google may use what is sent to improve its products. Only the job ad and the facts sheet are sent.

## Replies and follow-ups

- **Reply check** (every search, or `check_replies.bat`): reads Gmail over IMAP with the same app password, **read-only** - nothing is marked as read, moved or deleted, and nothing from your inbox is sent anywhere. A reply is matched by: it answers your application email, it comes from the address or company domain you applied to, or the company name is in the sender/subject. Job-board emails (ITPro copies etc.) are ignored.
- **Reply column:** Interview, Assessment, Rejected, Replied, Acknowledged (automatic "we received your application"), Bounced (your email did not arrive). You get a Windows notification for interviews, assessments and bounces. The sorting is rule-based, so open the email before acting on it.
- **Follow-ups** (`followup.bat`): one per email address, only for email applications at least 10 days old with no reply (an automatic acknowledgement does not count), never bounced and never followed up. It checks replies first and stops if Gmail can't be read. Sent as a reply in the same thread, no attachment. Text: `config\followup_template.txt`; days: `replies:` in `config\settings.yaml`. ITPro form applications have no address, so they get no follow-up.

## Ranking: Match %, Pick % and Fit check

- **Match %** - rule-based fit to the skills section of your CV (unchanged).
- **Pick %** - learned from your own Y/N choices (jobs left without a Y for 3+ days count as passed). Shows how much a job looks like the ones you usually pick; **Why this Pick %** says what pushed it up or down. Waiting jobs are sorted by Match % and Pick % together. Runs on your laptop only.
- **Fit check (Gemini)** - High / Medium / Low plus one sentence: the strongest match and the biggest gap. Same key and the same limits as the letters (Gemini sees only the ad and the CV facts sheet). Only goes into your tracker. Image-only ads are skipped. Up to 25 per search run (`fit_check:` in settings).

## Faster searches

An ad page opened in the last 7 days is not opened again - its saved details are reused. Searches went from 5-17 minutes to about 2. Change it with `refetch_details_after_days` in `config\settings.yaml` (0 = open every page every time).

## Remote jobs

Fully remote jobs are left out of the tracker and never applied to, even if marked Y (`filters: skip_fully_remote` in settings). Hybrid ones are kept. A job counts as remote when its location/type says Remote, its title says Remote, or the ad says things like "Work mode: Remote", "fully remote", "remote role" (and does not say hybrid).

## Setting it up

**[SETUP.md](SETUP.md)** is the full step-by-step guide. In short:

1. Install Python 3.11 or newer and download this project.
2. Run `setup.bat` and paste your Gmail app password, Gemini key and DeepSeek key into `.env`.
3. Put your CV PDF in `my_cv` and run `setup_cv.bat`.
4. Check the preview and `my_cv\IMPORT_REPORT.txt`.
5. Run `run_search.bat`.

## Changing things

- `config\profile.yaml`: your details, CV skills, role types, which job titles to keep or drop, the project sentences used in emails. When your CV changes, replace the PDF in `my_cv` and run `setup_cv.bat` again.
- `config\email_template.txt`: the email subject and body. Placeholders like `{company}` are filled in automatically.
- `config\settings.yaml`: minimum match score, which site categories to check, email limits per run (15), delays, notifications, optional OCR.

## Image ads (OCR) - turned on

Most topjobs ads are pictures. The agent reads them with Tesseract OCR (`C:\Program Files\Tesseract-OCR`), about 2 seconds per ad, so skills and application emails in the image are found too. OCR text can contain small reading mistakes, so open the link before saying Y. To turn it off, set `ocr: enabled: false` in `config\settings.yaml`.

## Files

| Path | What it is |
|---|---|
| `Internship_Tracker.xlsx` | Your working list (edit the Y/N column only) |
| `reports\` | One report per search and per apply run, copies of every email and follow-up sent (`sent_emails\`), and letters for jobs you apply to yourself (`apply_yourself\`) |
| `logs\agent.log` | What happened on each run (check here if something looks wrong) |
| `data\jobs.db` | The agent's memory: jobs seen, applications, replies, follow-ups, generated CVs |
| `.env` | Your passwords and keys. **Never share it** |
| `my_cv\` | Your CV PDFs and the import report |
| `config\profile.yaml` | Your details, skills and job search rules. Made from `config\profile.example.yaml` |
| `config\cv_master\` | Your base CVs as editable text - every tailored CV is built from these |
| `cv\tailored\` | One folder per Y job: the CV that will be sent + `changes.txt` |

The code is in Git, so every change can be seen and undone. `.env`, your CVs, `config\profile.yaml`, the tracker, the database, reports and logs are kept out of it (`.gitignore`).

## Limits to know

- Job sites change their pages. If a site shows an error in the search report, the scraper for that site needs a fix.
- Rules decide the match score, so read the ad before saying Y.
- Sending is capped at 15 emails per run with a pause between each.
- The repost check compares company + title exactly (ignoring "Pvt Ltd", punctuation and case). A repost with a reworded title is not caught - the tracker's Notes still say "Also posted on ..." for same-run duplicates.
