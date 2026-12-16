# Set up Role Scout with your own CV

Follow this once to run Role Scout on your own Windows PC, with your own CV and accounts. Allow about 20 minutes.

**Nothing is sent to an employer until you mark a job `Y` and confirm.** You can set everything up and run searches without applying to anything.

- [What you need](#what-you-need)
- [Step 1: Download it](#step-1-download-it)
- [Step 2: Run setup.bat](#step-2-run-setupbat)
- [Step 3: Add your keys](#step-3-add-your-keys)
- [Step 4: Add your CV](#step-4-add-your-cv)
- [Step 5: Check what it read](#step-5-check-what-it-read)
- [Step 6: Run your first search](#step-6-run-your-first-search)
- [Step 7: Apply for the first time](#step-7-apply-for-the-first-time)
- [Optional extras](#optional-extras)
- [Setting it up without DeepSeek](#setting-it-up-without-deepseek)
- [Troubleshooting](#troubleshooting)
- [Keeping your details private](#keeping-your-details-private)

## What you need

| You need | Why | Cost |
|---|---|---|
| Windows 10 or 11 with Microsoft Edge | Edge reads one of the job sites and prints your CV | Free |
| [Python 3.11 or newer](https://www.python.org/downloads/) | Runs the scripts. **Tick "Add python.exe to PATH"** on the first install screen | Free |
| Microsoft Excel | You mark jobs in the Excel tracker | - |
| Your CV as a PDF | Exported from Word, Google Docs or Canva, not a scan or photo | - |
| A Gmail account | Sends your applications and checks for replies | Free |
| A Google Gemini API key | Writes and checks the cover letters | Free tier |
| A DeepSeek API key | Reads your CV and tailors it to each job | Prepaid, needs a small top-up |

The Gmail, Gemini and DeepSeek keys are each optional for just running searches. This is what you lose without them:

| Missing | What happens |
|---|---|
| Gmail | No applications by email and no reply check |
| Gemini | You get the standard cover letter, new CV summaries aren't used, and there's no fit check |
| DeepSeek | Your CV is sent unchanged, and you [enter your CV by hand](#setting-it-up-without-deepseek) |

## Step 1: Download it

1. On the GitHub page, click **Code > Download ZIP**.
2. Right-click the ZIP, choose **Extract All**, and put the folder somewhere simple, such as `D:\role-scout`. Don't run it from inside the ZIP.

If you use Git, run this instead, with the address from the **Code** button:

```
git clone https://github.com/basidh20/role-scout.git
```

## Step 2: Run setup.bat

Double-click `setup.bat`. It takes a few minutes the first time and:

- installs what Role Scout needs in a private `.venv` folder,
- creates your own `.env` and `config\profile.yaml` from the blank templates,
- opens `.env` in Notepad for the next step.

If Windows says it protected your PC, click **More info > Run anyway**. Windows shows this for scripts downloaded from the internet.

## Step 3: Add your keys

Paste each value straight after its `=` sign in `.env`, then save and close Notepad.

**Gmail** (`GMAIL_ADDRESS` and `GMAIL_APP_PASSWORD`)
1. Turn on 2-Step Verification for the Gmail account.
2. Go to https://myaccount.google.com/apppasswords and create an app password called "Role Scout".
3. Paste the 16 letters. This is **not** your normal Gmail password.

**Gemini** (`GEMINI_API_KEY`)
1. Go to https://aistudio.google.com/apikey and create a key.
2. Paste it in.

**DeepSeek** (`DEEPSEEK_API_KEY`)
1. Create an account at https://platform.deepseek.com and add a small balance.
2. Create an API key and paste it in.

To change a key later, open `.env` with Notepad.

## Step 4: Add your CV

1. Put your CV in the `my_cv` folder and name it `General.pdf`.
2. Double-click `setup_cv.bat`. It takes 1 to 3 minutes per CV.

**Do you have different CVs for different roles?** Add them next to `General.pdf` with these exact names. The job title then decides which one is sent.

| File name | Used for |
|---|---|
| `General.pdf` | Everything that doesn't match a row below |
| `SE.pdf` | Software, full-stack, backend, frontend, web and mobile roles |
| `QA.pdf` | Testing and quality assurance |
| `DevOps.pdf` | DevOps, cloud and infrastructure |
| `BA.pdf` | Business analysis |

`setup_cv.bat` then fills in:

- `config\cv_master\`: your CV as editable text,
- `config\profile.yaml`: your name, contact details, degree and skills.

Your email address, phone number and links are replaced with placeholders before your CV is sent to DeepSeek or Gemini, and put back on your PC.

## Step 5: Check what it read

**Don't skip this.** Role Scout redraws your CV in its own one-page layout, and that version is what employers get.

1. Read `my_cv\IMPORT_REPORT.txt`. Fix anything listed as **NOT FOUND in your PDF**, and add back any missing lines that matter.
2. Open `cv\master_preview\General_CV.pdf` and compare it with your own CV.
3. Open `config\profile.yaml` in Notepad and check the top part: name, email, phone, degree, year of study and skills.
4. To fix the CV, edit `config\cv_master\General.yaml` in Notepad and keep the same layout and spacing. Then double-click `preview_cv.bat` to see the result.

## Step 6: Run your first search

1. Double-click `run_search.bat`. The first run is the slowest, because every ad is new.
2. Open `Internship_Tracker.xlsx`, which appears in the main folder. New jobs are blue, at the top.
3. Type `Y` (apply) or `N` (skip) in the yellow column.
4. **Save and close Excel.** The other scripts can't read your choices while it's open.

**Which jobs it looks for:** by default, only jobs with "intern" or "internship" in the title, in software, QA, DevOps, AI and business analysis. Fully remote jobs are left out. See [Optional extras](#optional-extras) to change this.

## Step 7: Apply for the first time

Start with one job you really want, so you can see how everything works.

1. Mark one job `Y`, then save and close Excel.
2. Double-click `generateCV.bat`. Read the new CV in `cv\tailored\`, and `changes.txt` next to it.
3. Double-click `preview_emails.bat`. It saves the exact email or form in `reports\sent_emails\` and sends nothing.
4. Read the preview.
5. Double-click `apply.bat`. It shows what it will do and asks before sending.

Some jobs need a login or a website form that Role Scout can't submit. It opens those pages for you with the cover letter on your clipboard, and you submit them yourself. You can also do these later with `assist.bat`.

The [README](README.md) covers everyday use, replies and follow-ups.

## Optional extras

**Read job ads that are pictures.** Many topjobs.lk ads are images. Install [Tesseract OCR](https://github.com/UB-Mannheim/tesseract/wiki) in its default folder and Role Scout uses it automatically.

**Change which jobs it finds:**

| To change | Edit | Setting |
|---|---|---|
| Job level | `config\profile.yaml` | `internship_terms` (words the title must contain) |
| Types of role | `config\profile.yaml` | `roles` (delete a line to stop seeing that type) |
| Titles to leave out | `config\profile.yaml` | `exclude_title_terms` |
| Fully remote jobs | `config\settings.yaml` | `skip_fully_remote` (`false` includes them) |
| Lowest match score shown | `config\settings.yaml` | `min_score` |
| Which job sites to search | `config\settings.yaml` | `enabled` under each site |

Changing the job level has limits: the ITPro.lk search only reads that site's internship list, so other levels come from the other three sites.

**Change the letter wording:** edit `config\email_template.txt` (standard letter) or `config\tailored_template.txt` (greeting and closing of tailored letters).

**Your CV changed?** Replace the PDF in `my_cv` and run `setup_cv.bat` again. It saves your old files in `config\old` first.

## Setting it up without DeepSeek

You can type your CV in yourself instead of using `setup_cv.bat`.

1. Copy `config\cv_master_example\General.yaml` into `config\cv_master\`. Open the copy and replace the made-up student's details with yours, keeping the same layout.
2. Create the folder `cv\General` and put your CV PDF in it, for example `cv\General\Nimal_Perera_CV.pdf`.
3. In `config\profile.yaml`, replace everything **above** the `JOB SEARCH RULES` line with this, using your own details:

```yaml
name: "Nimal Perera"
email: "nimal@example.com"
phone: "+94 77 000 0000"
linkedin: ""
github: ""
degree: "BSc (Hons) in Computer Science"
university: "Example University"
university_short: "Example University"
year_of_study: "third-year"
summary_opening: "Computer Science undergraduate at Example University"
ai_credentials: []

cv:
  send_as: "Nimal_Perera_CV.pdf"          # the file name employers see
  files:
    General: "cv/General/Nimal_Perera_CV.pdf"
  priority: []
  default: General

project_lines:
  - when: []
    text: "I recently built LibraryHub, a library management system, using Java, Spring Boot and MySQL."

letter_facts: []

# One line per skill: the name, then the words that show it in a job ad
skills:
  Java: ['\bjava\b(?!\s*script)']
  Python: ['\bpython\b']
  SQL: ['\bsql\b']
  React: ['\breact(\.?js)?\b']

email_exclude_skills: []
email_core_skills: ["Java", "Python", "SQL"]
secondary_skills: {}
```

4. Double-click `preview_cv.bat` to check your CV, then continue from [Step 6](#step-6-run-your-first-search).

## Troubleshooting

| You see | Do this |
|---|---|
| `Run setup.bat first.` | Double-click `setup.bat` |
| `Python was not found` | Install Python, tick "Add python.exe to PATH", then run `setup.bat` again |
| `Package install failed` | Check your internet connection and run `setup.bat` again |
| `profile.yaml has no name or skills yet` | Run `setup_cv.bat` (Step 4) |
| `No PDF in the my_cv folder` | Put your CV there as a PDF |
| `Could not read text from ...` | The PDF is a scan. Export it again from Word, Google Docs or Canva |
| `More than one PDF in my_cv and I don't know which is which` | Use the exact names in Step 4 |
| `setup_cv.bat needs DeepSeek` | Add the key to `.env`, or [enter your CV by hand](#setting-it-up-without-deepseek) |
| `DeepSeek balance is empty` | Add balance on the DeepSeek site. Until then your CV is sent unchanged |
| `GMAIL_ADDRESS / GMAIL_APP_PASSWORD missing`, or a login error | Check the app password in `.env` (Step 3) |
| It asks you to close Excel | Save and close the tracker, then press Enter |
| `Not applying yet` next to a job | Run `generateCV.bat` first, then `apply.bat` again |
| A job site shows an error in the search report | That site probably changed its pages, so its scraper needs a fix. The other sites still work |
| Anything else | Look at the end of `logs\agent.log` |

## Keeping your details private

- **Never share `.env`.** It holds your Gmail app password and API keys.
- **Sharing with a friend?** Send them the GitHub link, not your own folder. Your folder contains your CV, keys and application history.
- **Using Git?** `.gitignore` already keeps your `.env`, CVs, profile, tracker and reports out of your commits. Don't force-add them.
- **What the AI services receive:** the job ad and your CV content, without your email, phone number, links or referees' contact details. On Gemini's free tier, Google may use what is sent to improve its products.
