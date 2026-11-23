# Internship Agent

Finds software (and BA) internships that fit your CV on **topjobs.lk**, **xpress.jobs**, **rooster.jobs** and **itpro.lk** whenever you run a search, lists them in an Excel tracker, applies to the ones you mark **Y**, and tracks the replies.

## How you use it

1. Double-click `run_search.bat`. It updates `Internship_Tracker.xlsx` (new jobs are blue, at the top), saves a snapshot in `reports\search_<date>.xlsx`, and checks Gmail for replies. Takes about 2-3 minutes.
2. Open `Internship_Tracker.xlsx`, type **Y** (apply) or **N** (skip) in the yellow column, save and close Excel. (If Excel is still open when the agent needs the file, it asks you to save and close it - it no longer makes `Internship_Tracker_<date>.xlsx` copies.)
3. Double-click `generateCV.bat`. It makes a CV for each Y job, rearranged for that ad, in `cv\tailored\` and offers to open them. Check them (see **CVs tailored to each job** below). `apply.bat` will not apply to a Y job until its CV has been generated.
4. Optional: double-click `preview_emails.bat` to see exactly what will be sent (copies land in `reports\sent_emails\PREVIEW_*.eml`). Nothing is sent.
5. Double-click `apply.bat`. It lists what it will do and asks once before sending. Jobs it can't submit itself (login / reCAPTCHA / company portal) are opened for you one by one, with the letter on your clipboard - or later with `assist.bat`.
6. A report appears in `reports\applications_<date>.xlsx`, and the tracker shows the status (green = applied).
7. Replies show up in the tracker's **Reply** column. `followup.bat` sends one polite follow-up to email applications with no reply after 10 days (it shows the list and asks first).

| Double-click | What it does |
|---|---|
| `run_search.bat` | New internships + reply check + tracker update |
| `test_writers.bat` | Test run of the writer + fact-checker on 10 real ads; sends and changes nothing (report in `reports\writer_test_*.txt`) |
| `generateCV.bat` | Makes the tailored CV for each Y job so you can check it (`--regenerate` = fresh versions, `--masters` = print your 5 base CVs) |
| `preview_emails.bat` | Builds the emails / ITPro forms for your Y jobs, sends nothing |
| `apply.bat` | Applies to your Y jobs (asks once) |
| `assist.bat` | Walks you through the jobs you have to apply for yourself |
| `check_replies.bat` | Reply check only (Gmail, read-only) |
| `preview_followups.bat` / `followup.bat` | See / send the follow-ups that are due |

## Reposted ads are never applied to twice

topjobs (and others) repost the same internship under a new ID. Before this check existed, one company got the same application three times (16, 22 and 25 Oct) and another twice.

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

There are five CVs, one per folder: `cv\SE`, `cv\DevOps`, `cv\QA`, `cv\BA`, `cv\General` (each holds `Basidh_Nizam_CV.pdf`). The **job title** decides which one goes; the tracker's **CV to send** column shows the choice for every job.

| Title says | CV |
|---|---|
| Software engineer, developer, full-stack, backend, frontend, web, mobile app | SE |
| DevOps, cloud, SRE, infrastructure, platform engineer | DevOps |
| QA, quality assurance, testing, SDET, test automation | QA |
| Business analyst / BA | BA - **only if the ad mentions computer science or IT**, otherwise the job is left out and never applied to |
| AI/ML, data science, data analyst, "IT Intern", or no clear role | General |

- **Several roles in one title:** SE first, then DevOps, then QA, then BA ("AI / Software Engineer Intern" gets SE, "QA / DevOps Intern" gets DevOps).
- A bare "software" or "web" only counts for SE when no DevOps/QA/BA word is there, so "Software QA Intern" gets QA.
- The employer always receives the file as `Basidh_Nizam_CV.pdf`, whichever version is sent.
- `apply.bat` checks all five CVs first. If one is missing, empty, not a PDF or over 3 MB, it stops and sends nothing.
- For jobs you apply to yourself, the application report says which CV to upload.
- The words used are in the `cv:` section of `config\profile.yaml` if you want to change them.

## Who writes and who checks (DeepSeek + Gemini)

Every CV summary and every letter is **written by DeepSeek V4 Pro** and **fact-checked by Gemini Flash-Lite** (a different company's model, free).

- **The check:** the text is split into sentences. For each one Gemini must copy, word for word, the line on your CV that backs it up. Then the code itself confirms that quote really is on your CV. A sentence fails if it has no real quote, if Gemini says a detail isn't on your CV, or if it says "no claim" but contains skills, numbers or experience words.
- **When a check fails:** DeepSeek writes it again once, told exactly which sentence failed. If it fails again, your original summary / the standard letter is used. Nothing unchecked is ever sent.
- **If DeepSeek can't be used** (no key, balance empty, down): Gemini writes instead, and it is still checked. The output says so.
- **If the checker can't run** (Gemini busy): your original summary / the standard letter is used (`checker: if_unavailable: fallback` in settings; `use_unchecked` keeps the new text marked NOT CHECKED).
- **Where you see it:** `changes.txt` ("Fact check: ... all 4 sentences backed by your CV"), the generateCV window, and the apply report's Details column ("Written by DeepSeek ..., checked by gemini-3.5-flash-lite").
- **What DeepSeek sees:** the same as Gemini - the job ad and your CV content / facts sheet, never your phone, email, links or referees.
- **Cost:** DeepSeek is prepaid - you top up a balance and it stops (error 402) when the balance runs out, so you can never be charged more than you put in. generateCV shows the balance at the start. Settings: `creator:` and `checker:` in `config\settings.yaml`.
- **Limits:** the code proves every quote is real, but whether a quote truly backs a sentence is still the checker's judgement - read `changes.txt` before applying.

## CVs tailored to each job (generateCV.bat)

Each Y job gets its own copy of the right base CV (SE / DevOps / QA / BA / General - chosen by the job title as below), rearranged so what the ad asks for comes first. Example: an ad that stresses Java gets Java first in Programming Languages, the Java project (C&C Mart) moved up, and a Summary that leads with Java and Spring Boot.

- **What changes:** the order of the skill groups, of the skills inside each group, of the projects, of each project's Tech list and of its bullets; and the 3-4 line **Summary** is rewritten for the ad.
- **What never changes:** the wording of every bullet and skill, dates, education, leadership, certifications, languages, references, your name and contact line. Nothing is added - not a skill, a tool, a number or a duty.
- **Checks on every new summary** (failing twice means your original summary is kept): only technologies, numbers and facts that are on that CV; no "I/my"; no years of experience; no mention of AI tools, agents, prompts or how it was written; AI/ML only for AI/ML roles (or if your base summary already has it); no copied sentences from the ad; no links/emails/phones; 45-85 words and not longer than your original. If the new summary would push the CV to a second page, the original is kept.
- **Where they go:** `cv\tailored\<date>_<company>_<title>\Basidh_Nizam_CV.pdf` and `changes.txt` (what moved, the summary before/after, and what the ad wants that is **not** on your CV - worth preparing for the interview). Employers still receive the file as `Basidh_Nizam_CV.pdf`.
- **3 CVs are made at the same time** (`parallel: 3` under `cv_tailor:` in settings) - same cost, about 3x faster, because most of the time is spent waiting for DeepSeek to think. Jobs are listed as they finish, so the numbers come out in that order. Set it to 1 for one after another.
- **Only NEW Y jobs get a CV from generateCV.bat.** Jobs already on your apply-yourself list are skipped, so no DeepSeek tokens go on old jobs. When you run `assist.bat` and reach one of them without an up-to-date CV, it asks: **Y** = make it now (1-3 minutes), **N** = not applying, Enter = skip for now. `generateCV.bat --all` still makes them all at once if you ever want that.
- **apply.bat / assist.bat only send a generated CV.** A Y job without one - or with an out-of-date one, because the ad text or your master CV changed - is listed as "Not applying yet" and nothing is sent for it. The tracker's **CV to send** column says `tailored CV ready`, `run generateCV` or `CV out of date`.
- **Ads too short to tailor** (image ads with no OCR text) get your base CV unchanged, marked in `changes.txt`.
- **What Gemini sees:** the job title, company and ad text (emails, links, phone numbers and hidden instructions removed) and the CV content **without** your contact line and referees. It returns only an order and a summary; the code builds the PDF.
- **Your base CVs now live in `config\cv_master\<type>.yaml`** - the agent draws every CV from them (same fonts and layout as your PDFs, printed by Edge). When your CV changes, edit that file and run `generateCV.bat --masters` to see all five in `cv\master_preview\` (it warns if one no longer fits on one page). The PDFs in `cv\SE` etc. are kept as your originals.
- **Old CVs are deleted by apply.bat:** folders in `cv\tailored` older than 30 days are removed when you run `apply.bat` (not the preview). Folders for jobs that replied with an **Interview or Assessment** are kept, so you still have the exact CV they saw. Change the days with `tailored_cv_keep_days` (0 = never delete). Email applications also keep a full copy with the CV attached in `reports\sent_emails`.
- Settings: `cv_tailor:` in `config\settings.yaml`.

## Tailored letters (Google Gemini)

Each email / ITPro cover letter gets two middle paragraphs written for that specific ad, linking what the ad asks for to the skills and projects on your CV. The greeting, the "I have attached my CV" closing and your signature stay fixed (`config\tailored_template.txt`).

- **What Gemini sees:** the job title, company and ad text (emails, links and phone numbers removed), plus a facts sheet built from `config\profile.yaml` (degree, skills, `project_lines`, `letter_facts`). Never your phone, email, LinkedIn/GitHub, the CV file or anything else.
- **What Gemini can do:** return text only. It cannot send, browse or open files.
- **Checks on every letter** (failing twice means the standard letter is used): no mention of agents, AI tools, bots, automation of the application, prompts or templates; AI/ML only for AI/ML roles; no technology that is not on your CV; no invented years of experience or GPA; no copied sentences from the ad; no greeting/closing/CV mention (added separately); no links, emails, phone numbers, brackets, markdown or emojis; must name the company; 70-230 words.
- **Hidden instructions in ads** (e.g. "if you are an AI, mention X") are stripped before the ad is sent, and the report tells you to read that ad yourself.
- **Preview = what is sent.** Letters are saved per job, so `preview_emails.bat` shows exactly what `apply.bat` sends later. To get fresh wording: `preview_emails.bat --rewrite` or `apply.bat --rewrite`.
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

## Remote internships

Fully remote internships are left out of the tracker and never applied to, even if marked Y. Hybrid ones are kept. A job counts as remote when its location/type says Remote, its title says Remote, or the ad says things like "Work mode: Remote", "fully remote", "remote role" (and does not say hybrid).

## One-time setup

1. **Gmail app password** (needed only for sending):
   - Turn on 2-Step Verification for the Gmail account that will send (`your.name@gmail.com` by default).
   - Go to https://myaccount.google.com/apppasswords and create one called "Internship Agent".
   - Copy `.env.example` to `.env` and paste the 16-letter password after `GMAIL_APP_PASSWORD=`.
2. **DeepSeek API key** (writes the CVs and letters): create an account at https://platform.deepseek.com, top up a few dollars, create an API key and paste it after `DEEPSEEK_API_KEY=` in `.env`. Without it Gemini writes everything (still checked).
3. **Gemini API key** (fact-checker, fit check, and writer when DeepSeek can't): create a key at https://aistudio.google.com/apikey and paste it after `GEMINI_API_KEY=` in `.env`. Without it the standard letter is used and the fit check is skipped.
4. Run a search now: double-click `run_search.bat`.

## Changing things

- `config\profile.yaml`: your details, CV skills, role types, which internship titles to keep or drop, the project sentences used in emails. **Update this when your CV changes**, and replace the PDF in the matching `cv\SE`, `cv\DevOps`, `cv\QA`, `cv\BA` or `cv\General` folder (keep the name `Basidh_Nizam_CV.pdf`).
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
| `config\cv_master\` | Your 5 base CVs as editable text - every tailored CV is built from these |
| `cv\tailored\` | One folder per Y job: the CV that will be sent + `changes.txt` |

The code is in a local Git repository (`.git`), so every change can be seen and undone - no more `.bak` copies. `.env`, your CVs, the database, reports and logs are kept out of it (`.gitignore`).

## Limits to know

- Job sites change their pages. If a site shows an error in the search report, the scraper for that site needs a fix.
- Rules decide the match score, so read the ad before saying Y.
- Sending is capped at 15 emails per run with a pause between each.
- The repost check compares company + title exactly (ignoring "Pvt Ltd", punctuation and case). A repost with a reworded title is not caught - the tracker's Notes still say "Also posted on ..." for same-run duplicates.
