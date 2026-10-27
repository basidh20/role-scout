# Internship Agent

Finds software (and BA) internships that fit your CV on **topjobs.lk**, **xpress.jobs**, **rooster.jobs** and **itpro.lk** every 12 hours, lists them in an Excel tracker, and applies by email to the ones you mark **Y**.

## How you use it

1. Every 12 hours the agent updates `Internship_Tracker.xlsx` (new jobs are blue, at the top) and saves a snapshot in `reports\search_<date>.xlsx`. You get a Windows notification when something new appears.
2. Open `Internship_Tracker.xlsx`, type **Y** (apply) or **N** (skip) in the yellow column, save and close Excel.
3. Optional: double-click `preview_emails.bat` to see exactly what will be sent (copies land in `reports\sent_emails\PREVIEW_*.eml`, open with Outlook/Mail). Nothing is sent.
4. Double-click `apply.bat`. It lists what it will do and asks once before sending.
5. A report appears in `reports\applications_<date>.xlsx`, and the tracker shows the status (green = applied).

## What "Agent can apply?" means

| Value | What happens when you mark Y |
|---|---|
| Yes - agent emails your CV | Sends an email from your Gmail to the employer's application address, CV attached (it shows up in your Gmail Sent folder) |
| No - needs login | XpressJobs "Apply" needs your XpressJobs account. Listed in the report with the link |
| No - site form with reCAPTCHA | topjobs/Rooster web form. Listed with the link (no account needed) |
| Yes - agent fills the ITPro.lk form | Submits ITPro's "Apply now" form: your name, email, the same cover letter as the emails, and your CV. "Email me a copy of my job application" is always ticked, so ITPro emails you a copy. Skipped if ITPro says you already applied. A text copy is saved in `reports\sent_emails\*_ITPro_form.txt` |
| No - company website | The ad sends you to the company's own careers portal |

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
- The employer always receives the file as `T_H_Basidh_Nizam_CV.pdf`, whichever version is sent.
- `apply.bat` checks all five CVs first. If one is missing, empty, not a PDF or over 3 MB, it stops and sends nothing.
- For jobs you apply to yourself, the application report says which CV to upload.
- The words used are in the `cv:` section of `config\profile.yaml` if you want to change them.

## Tailored letters (Google Gemini)

Each email / ITPro cover letter gets two middle paragraphs written for that specific ad, linking what the ad asks for to the skills and projects on your CV. The greeting, the "I have attached my CV" closing and your signature stay fixed (`config\tailored_template.txt`).

- **What Gemini sees:** the job title, company and ad text (emails, links and phone numbers removed), plus a facts sheet built from `config\profile.yaml` (degree, skills, `project_lines`, `letter_facts`). Never your phone, email, LinkedIn/GitHub, the CV file or anything else.
- **What Gemini can do:** return text only. It cannot send, browse or open files.
- **Checks on every letter** (failing twice means the standard letter is used): no mention of agents, AI tools, bots, automation of the application, prompts or templates; AI/ML only for AI/ML roles; no technology that is not on your CV; no invented years of experience or GPA; no copied sentences from the ad; no greeting/closing/CV mention (added separately); no links, emails, phone numbers, brackets, markdown or emojis; must name the company; 70-230 words.
- **Hidden instructions in ads** (e.g. "if you are an AI, mention X") are stripped before the ad is sent, and the report tells you to read that ad yourself.
- **Preview = what is sent.** Letters are saved per job, so `preview_emails.bat` shows exactly what `apply.bat` sends later. To get fresh wording: `preview_emails.bat --rewrite` or `apply.bat --rewrite`.
- The report's Details column says "Letter: tailored" or why the standard letter was used.
- **Privacy:** on Gemini's free tier Google may use what is sent to improve its products. Only the job ad and the facts sheet are sent.

## Remote internships

Fully remote internships are left out of the tracker and never applied to, even if marked Y. Hybrid ones are kept. A job counts as remote when its location/type says Remote, its title says Remote, or the ad says things like "Work mode: Remote", "fully remote", "remote role" (and does not say hybrid).

## One-time setup

1. **Gmail app password** (needed only for sending):
   - Turn on 2-Step Verification for the Gmail account that will send (`your.name@gmail.com` by default).
   - Go to https://myaccount.google.com/apppasswords and create one called "Internship Agent".
   - Copy `.env.example` to `.env` and paste the 16-letter password after `GMAIL_APP_PASSWORD=`.
2. **12-hour schedule**: right-click `schedule_task.ps1` -> Run with PowerShell (or: `powershell -ExecutionPolicy Bypass -File schedule_task.ps1`). Runs at 08:00 and 20:00; if the laptop was off, it runs when it can.
   - Remove it: `Unregister-ScheduledTask -TaskName "Internship Agent - Search" -Confirm:$false`
3. **Gemini API key** (for tailored letters): create a key at https://aistudio.google.com/apikey and paste it after `GEMINI_API_KEY=` in `.env`. Without it the standard letter is used.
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
| `reports\` | One report per search and per apply run, plus copies of every email sent |
| `logs\agent.log` | What happened on each run (check here if something looks wrong) |
| `data\jobs.db` | The agent's memory of jobs already seen and applied to |

## Limits to know

- Job sites change their pages. If a site shows an error in the search report, the scraper for that site needs a fix.
- Rules decide the match score, so read the ad before saying Y.
- Sending is capped at 15 emails per run with a pause between each.
