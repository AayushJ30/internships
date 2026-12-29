# Summer 2027 EE internship board + tracker

A free website that runs on GitHub with no AI and no paid plans.

- **Job board:** EE/hardware internships in the US. Every day GitHub refreshes the list from Simplify's internship list, vanshb03's internship list, and ~450 company job boards (Greenhouse, Lever, Ashby, Workday) that have posted hardware internships before.
- **Info box** under each posting: season, pay, deadline, graduation window, fit score, work-authorization rules and any recruiter contact the posting lists. All of it comes from keyword rules, so treat it as a guide and always check the posting.
- **Tracker:** "I applied" adds a row with the company, role, link and today's date. You change the status with the dropdown. Rows on Applied for 30 days after their date applied turn Ghosted.
- **Stats:** charts of your applications, response rate and how long answers take.

## One-time setup (about 15 minutes)

1. Sign in at github.com and click **New repository**. Name it something like `internships`, set it to **Public** (free Pages needs that; your tracker never leaves your browser unless you turn on Sync), and click **Create**.
2. On the new repo page click **uploading an existing file**. Drag in everything from this zip, *including* the `.github` folder, then click **Commit changes**.
   - Mac Finder hides `.github`. Press Cmd+Shift+. to show it. If the upload still skips it, make the two files by hand: **Add file → Create new file**, name it `.github/workflows/update-jobs.yml`, paste in that file's contents, and do the same for `.github/workflows/tests.yml`.
3. **Settings → Actions → General →** under *Workflow permissions* pick **Read and write permissions → Save**.
4. **Settings → Pages →** *Source*: **Deploy from a branch**, *Branch*: **main** / **(root)** → **Save**.
5. **Actions** tab → **Update jobs** → **Run workflow**. The first run takes about 20–45 minutes because it reads hundreds of postings. After that it runs by itself every morning.
   - This is the first real test of the part that reads company boards and posting text. A green check means it worked. A red X means something broke, so open the run and read the log.
6. Your site is at `https://<your-username>.github.io/internships/`. Bookmark it.
7. **Get the daily email (new-job alerts):** on your repo page click **Watch → All Activity** (or **Custom → Issues**). Then check github.com → your picture → **Settings → Notifications** and make sure **Email** is ticked for *Watching* and for *Participating, @mentions*. The alert issue also @mentions you, so the email arrives either way as long as @mention emails are on.
8. **Optional, sync across devices:** see "Sync" below.

### Already set up the earlier copy?

Upload everything **except the `data` folder**, so you keep the boards and posting text your repo already collected. Then press **Run workflow** once. The first run of this version adds the new fields (fit, grad window, calendar-ready deadlines) and re-reads older postings over the next day or two, 400 a day. Your tracker rows load on their own and gain the new columns, and nothing is lost.

## New in this version

1. **New-job alerts:** after each daily run, GitHub opens an issue titled "New EE internships for …" listing postings first seen that day that match at least 4 of your skills, best fit first, and closes yesterday's. No issue on days with nothing new. Postings that need citizenship, a clearance or ITAR are left out. Settings are under `alerts` in `config.json`. Alerts with 4+ matches start once posting text has been read, since a title alone rarely names 4 skills.
2. **Deadline calendar:** cards with a deadline have **Save to calendar**, which downloads an .ics file with a reminder the morning before. In the tracker, **Export follow-up dates (.ics)** downloads every follow-up date and interview date in one file.
3. **Sync across devices:** your tracker can live in a private GitHub Gist so your laptop and phone match. Rows merge by id, and the newest edit of each row wins. Deletes carry over. See "Sync" below.
4. **New since last visit:** postings first seen after your last visit get a **New** badge, and **New only** shows just those. A visit is a stretch of page loads less than 2 hours apart, so badges don't vanish on a reload.
5. **Fit score:** replaces the skill count. Each skill match is worth `per_skill`, a location in `preferred_states` adds `state_bonus` (or a remote role adds `remote_bonus`), a grad window that includes May 2029 adds `grad_fit_bonus`, and one that rules it out adds `grad_miss_penalty`. Tune the numbers under `fit` in `config.json` (it starts with Illinois as the only preferred state). They apply on the next run, or press **Run workflow**. Sort by **Best fit**.
6. **Grad-year filter:** the card shows the graduation window the posting asks for (like "Dec 2027 – Jun 2029" or "2028 or later") and says whether May 2029 fits. **Hide grad years that rule out May 2029** is on by default. Postings that don't say keep showing. Your month is `my_grad` in `config.json`.
7. **Follow-up reminders:** a **Follow up by** column, 7 days after you apply. Overdue rows turn yellow, **Needs follow-up** in the row filter shows rows due today or overdue, and **Done** clears one. Changing the date applied moves an automatic follow-up date; a date you typed yourself stays.
8. **Interview details:** moving a row to Interview asks for the round and date (you can skip). Every status change is kept, and the **▸** button on a row opens its history, interview rounds and contacts.
9. **Stars and tiers:** a ☆ and a Tier 1/2/3 picker on every card and tracker row. Filter by **Starred only** or a tier, and sort by tier, on both the board and the tracker. A star on a card carries into the tracker when you press "I applied".
10. **Closed postings:** each run notes postings that left the lists. Tracker rows for those show **Posting closed** (and there's a **Posting closed** filter), and starred postings that closed stay on the board with a **Closed** badge. A posting only counts as closed when every place it came from loaded fine that day, so a failed download never marks everything closed.
11. **Resume used:** a **Resume** column with a dropdown of the names in `resumes` in `config.json`. Edit the names any time; rows keep the name they already have.
12. **Outreach log:** under **▸** on each row, add the people you reached out to: name, how (email, LinkedIn, career fair…), date and whether they replied. The row's button shows the count.
13. **Stats tab:** applications per week, response rate (an answer is an interview, rejection or offer) with where each application ended up, and days from applying to the first answer. Plain SVG, nothing loaded from outside.
14. **Run health:** each run saves `data/status.json` (lists and boards read or failed, postings read, run time). The header shows the last run, and a yellow warning appears if the list is more than 36 hours old.
15. **Tests:** the `tests` folder has sample postings with the results the rules should give, plus whole-run simulations and browser tests of the tracker. The **Tests** workflow runs them on every push and shows a red X if a rule breaks. To run them yourself: `python -m unittest discover -s tests`, and for the page, `npm install --no-save jsdom@24.1.3` then `node tests/page_test.cjs`.

Also: the CSV has the new columns (follow-up, resume, star, tier, posting closed, interviews, contacts), backups include everything except your sync token, and old backups still restore. Restoring a backup over existing rows asks first. If the browser won't let the tracker save (a private window, or storage full), a yellow note says so, so you can download a backup before closing the tab.

## Sync (optional)

The token works like a password that can only touch your gists. It stays in that browser's storage. It isn't in backups, the CSV or your repo.

1. github.com → your picture → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**.
2. Name it `internship board sync` and pick an expiration (a year is fine; you'll need a new one after that).
3. *Repository access:* **Public repositories** (read-only, the default). Don't give it access to any repo.
4. *Permissions → Account permissions → **Gists** → **Read and write***. Leave everything else at *No access*.
5. **Generate token**, copy it, then on your site open **Tracker → Sync**, paste it and press **Save and sync**. Do the same on your other devices with the same token.

The page saves your tracker to one secret gist with a file called `ee-tracker.json`. Secret gists aren't listed anywhere, but anyone with the gist's link can open it, so don't share that link. It syncs when the page opens, a few seconds after each edit, and when you come back to the tab. **Stop syncing on this device** forgets the token in that browser. To stop for good, delete the token on GitHub.

## Good to know

- **The tracker lives in your browser** unless you turn on Sync. Use **Download backup** now and then. Use **Restore backup** to move it to another computer or browser (a restore replaces what's there).
- **Work-auth flags:** red means the posting asks for citizenship, a green card, a clearance or ITAR "U.S. person" status, and those are hidden by default. Yellow means it says "no sponsorship," or that it mentions export control. Both are often still fine for CPT/OPT students, so read the posting or ask the recruiter. The filters are keyword rules, so untick "Hide citizenship / clearance / ITAR" now and then to see what was hidden.
- **Grad windows are keyword rules too.** "Students graduating in 2028" reads as all of 2028. If a posting is phrased oddly the window can be off, so untick the grad filter now and then.
- **"Posting text not read yet"** means the job site doesn't publish its text as plain data, or the posting hasn't been read yet. The script reads up to 400 postings a day, and anything it couldn't read gets retried weekly.
- **Ghosting:** the 30 days count from the row's date applied. If you move a row back to Applied from another status, the 30 days start over that day.
- **Add a company:** in `config.json`, add an entry to `extra_boards`, e.g. `{"board": "gh|anduril", "company": "Anduril"}`. The token is the part of the company's job-board link after `greenhouse.io/`, `jobs.lever.co/` or `jobs.ashbyhq.com/`. For Workday use `wd|<host>|<site>`, e.g. `wd|nvidia.wd5.myworkdayjobs.com|NVIDIAExternalCareerSite`.
- **Change roles or skills:** edit `title_regex` (which titles count as EE) and `skills` in `config.json`. After you commit a change, the Tests workflow checks that every pattern is valid.
- **Turn alerts off:** set `"enabled": false` under `alerts` in `config.json`.
- **Next season:** change `season` and the two list URLs in `config.json` (e.g. `Summer2027` → `Summer2028`).
- If GitHub ever pauses the daily run after a long quiet stretch, go to **Actions → Update jobs → Enable workflow**. The site's yellow warning tells you when this has happened.
- **Files in `data/`** are written by the daily run: `jobs.json` (the board), `details_cache.json` (facts read from posting text), `boards.json` (company boards found), `seen.json` (when each posting first appeared), `closed.json` (postings that closed in the last 120 days) and `status.json` (how the last run went).

## What changed in the earlier fixed copy (Dec 28, 2026)

- The daily run can take up to 60 minutes instead of 30, and it stops reading new postings at 45 minutes so it always saves its results. Two runs can no longer overlap.
- "Export control" or "export license" lines no longer hide a posting. They show a yellow note instead, since many only mean a license review.
- Equal-opportunity lines that mention "citizenship status" no longer get a posting flagged as citizens-only.
- Ghosting counts from the date applied, so an old application you add by hand ghosts on time.
- Deleting a tracker row can be undone for a few seconds, and links can be edited after you add them.
- "Remote - Europe" style locations are no longer counted as US.
