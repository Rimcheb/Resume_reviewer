# Resume Reviewer demo rehearsal

One 11-minute screen recording with live narration. These are proposed parts for
the six members listed in the [README](../README.md). Confirm the speakers before
recording. Use the same reviewed build for both accounts.

## Before recording

- In a clean local checkout, record the output of `git rev-parse HEAD` and start
  the [quick start](../README.md#quick-start) or [Compose setup](../DOCKER.md).
  For a hosted recording, check `/version` against the intended build first.
  If the version is unknown, use the checked local build and label it local.
- Use two separate browser profiles. In B, create Casey at casey@example.com,
  choose Software engineering and sign in. Leave A signed out. Use fresh
  fictional credentials. Keep passwords, settings files and private URLs off screen.
- Open the three version links below in background tabs. Prepare any genuine
  participant notes the team can substantiate. Hide names and contact details.
- Check sound at each handoff. Keep one recording running from the start through
  logout. Open the résumé in B by 02:00 so the five-minute minimum can elapse.

## Run of show

### 00:00–01:05 · Rimcheb · Applicant

Show **Create an account**, register Jordan at jordan@example.com and log in.
Point out Browse. “Jordan wants to know whether the project description tells
a reviewer enough to judge their contribution. We’ll follow one suggestion
from the original résumé to a revision.”

### 01:05–02:00 · aluashas · Submission

Choose **Submit Resume**, Software engineering and paste these two lines.

```text
Library project
Built a search page
```

Request “Which outcome should I add?” Preview, point out that the text is still
unpublished, then submit to the signed-in feed. “Jordan can check the text and
ask a specific question before sharing.” Switch to Casey, find the entry using
the field filter and open it. Leave that tab open while the clock runs.

### 02:00–05:45 · amireness · What changed and why

Show the actual tagged files or saved evidence for each step. Use a separate
checkout and database for any older version. Never run old code on current data.

Use the [team survey analysis](https://docs.google.com/document/d/1GaK4-kPtZVnA47MxypeM9CTyszr_W4Uas1ApG-ajEgU/edit?tab=t.0#heading=h.qcmfzo2b1jwy)
for the narration. The team reports 30 respondents outside Minerva. The
number of answers varies by question. These are survey responses. Keep
observations from people trying particular builds separate.

| Time | Show | Talking points |
|---|---|---|
| 02:00–03:05 | [MVP 1](https://github.com/Rimcheb/Resume_reviewer/tree/mvp-1) | “28 of 30 respondents had needed a résumé review. Here the applicant pasted the text, got a comment and could [rate its usefulness](https://github.com/Rimcheb/Resume_reviewer/blob/mvp-1/templates/view_resume.html). What if the document was already in a file?” |
| 03:05–04:10 | [MVP 2](https://github.com/Rimcheb/Resume_reviewer/tree/mvp-2) | Show the [MVP 2 form](https://github.com/Rimcheb/Resume_reviewer/blob/mvp-2/templates/submit_resume.html). “Now the applicant can select a PDF or Word document. This version warns that extracted text replaces pasted text. Import saves retyping but can lose layout.” Give a real observation about upload only if the team has one. |
| 04:10–05:15 | [MVP 3](https://github.com/Rimcheb/Resume_reviewer/tree/mvp-3) | Point to the [four prompts](https://github.com/Rimcheb/Resume_reviewer/blob/mvp-3/templates/review_sections.html) and [timer](https://github.com/Rimcheb/Resume_reviewer/blob/mvp-3/backend/comments.py). “20 of the 28 people who answered the scoring question prioritized specific, constructive feedback. A line reference gives the applicant a place to start. The median time people said they would spend was 15 minutes. That's the target. Five minutes is the minimum, and waiting alone doesn't guarantee useful advice.” |
| 05:15–05:45 | [Later work](TESTING_HANDOFF.md) | Return to the recording build. Point out what came later, such as editable import review and preview. For each transition, give the real observation, version, decision and retest if known. Say which evidence is a survey, which is a session and where evidence is missing. |

### 05:45–07:30 · Gentle-mann · Reviewer

Show Casey’s line selector and the four prompts. Select line 2. Type or paste
the following answers as you explain why each helps.

| Prompt | Example |
|---|---|
| Clarity | Name the action the reader can take on the search page. |
| Formatting | Keep the project title on its own line. |
| Fit | Identify the language or tool you actually used. |
| Top changes | Name the users, say what they can find, and include a measured result only if you have one. |

Wait for **Post review** to unlock, then post. If the countdown needs more
time, explain the difference between the five-minute minimum and the
15-minute target. Leave time for Casey to finish reading.

### 07:30–09:15 · Khalifa535 · Owner and reviewer

Return to Jordan and refresh. Mark the review helpful and specific. Open
Casey’s profile. “One rating changes the count. The percentage appears after
three ratings of that kind.” Return, ask a follow-up and edit the second line
to “Built a page where library members can find books by title.” Show the
earlier version linked from the review. Mark **I used this**. Open the delete
confirmation and cancel so the example remains available.

### 09:15–11:00 · Nomoo0603 · Stack, deployment and logout

Show the setup actually used. “Flask renders the pages. The signed session
identifies the member. The owner can rate a peer’s review. SQLAlchemy saves the
result.” Point to the separate [Compose instructions](../DOCKER.md). “In that
configuration the web service calls a feedback API, and both use PostgreSQL.
The single-process quick start uses SQLite.” Only show `docker compose ps` if
running Compose. Explain that `/health` reports a responding process and
`/ready` checks storage. Distinguish any hosted build from this local example.

Log both accounts out. Open Account again and show the login prompt.

## After recording

Play back all six voices and check text size, the 3–5 minute version segment
and the final runtime. Verify the viewing link from an account with the same
access as the grader. Share one group link with all six members. Keep
[the recording task](https://github.com/Rimcheb/Resume_reviewer/issues/72)
open until the team confirms the assignments and recording.
