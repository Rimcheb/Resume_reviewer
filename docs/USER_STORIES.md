# Two-member acceptance walkthrough

Use a fresh local database, fictional data and separate browser profiles for
Jordan (applicant) and Casey (reviewer). Start with the [README](../README.md).
The PR links identify implementation work. Use the steps to check the actual
build, and record observations separately in the [testing log](TESTING_HANDOFF.md).

## Core workflow

| As a member I want to… | Check on the running app | Implementation |
|---|---|---|
| Register and sign in | Create both accounts, reject a repeated email and log in. Each member lands on Browse and sees only their own account settings. | [#49](https://github.com/Rimcheb/Resume_reviewer/pull/49) via [#129](https://github.com/Rimcheb/Resume_reviewer/pull/129), [#113](https://github.com/Rimcheb/Resume_reviewer/pull/113) |
| Ask about a specific part of my résumé | Jordan pastes two lines, chooses Software engineering and asks which outcome to add. Preview keeps the text unpublished. Submit once and find it in My Resumes. | [#50](https://github.com/Rimcheb/Resume_reviewer/pull/50), [#120](https://github.com/Rimcheb/Resume_reviewer/pull/120) |
| Start from an existing document | In a separate run, import a fictional PDF or DOCX. Check and correct its extracted text before saving. Cancel by leaving before publication and check that nothing was posted. | [#77](https://github.com/Rimcheb/Resume_reviewer/pull/77), [#118](https://github.com/Rimcheb/Resume_reviewer/pull/118), [#120](https://github.com/Rimcheb/Resume_reviewer/pull/120) |
| Find a relevant entry | Casey browses by field. Software engineering includes Jordan’s entry. A different field excludes it. Casey’s own list excludes it too. | [#51](https://github.com/Rimcheb/Resume_reviewer/pull/51), [#113](https://github.com/Rimcheb/Resume_reviewer/pull/113) |
| Leave useful feedback | Casey opens the entry, selects a line, completes the four prompts and submits after five minutes. Reload as Jordan and find the review on the chosen line. | [#52](https://github.com/Rimcheb/Resume_reviewer/pull/52), [#95](https://github.com/Rimcheb/Resume_reviewer/pull/95), [#97](https://github.com/Rimcheb/Resume_reviewer/pull/97), [#101](https://github.com/Rimcheb/Resume_reviewer/pull/101) |
| Ask a follow-up | Jordan asks a clarifying question under the review. Confirm the reply points back to the correct comment. | [#52](https://github.com/Rimcheb/Resume_reviewer/pull/52), [#117](https://github.com/Rimcheb/Resume_reviewer/pull/117) |
| Rate and understand feedback | Jordan marks Casey’s review helpful. The choice remains selected on reload. Casey cannot rate it. Open Casey’s name and check the count and public profile. | [#54](https://github.com/Rimcheb/Resume_reviewer/pull/54), [#55](https://github.com/Rimcheb/Resume_reviewer/pull/55), [#119](https://github.com/Rimcheb/Resume_reviewer/pull/119) |
| Keep the context of an edit | Jordan changes the second line. The existing review still links to the version Casey saw. Casey cannot edit the résumé and Jordan cannot edit Casey’s words. | [#53](https://github.com/Rimcheb/Resume_reviewer/pull/53), [#116](https://github.com/Rimcheb/Resume_reviewer/pull/116) |
| Remove my own work | Try Cancel before confirming deletion. Casey can withdraw their own comment. Jordan can delete the résumé. The removed entry disappears from Browse. Do this last. | [#53](https://github.com/Rimcheb/Resume_reviewer/pull/53), [#146](https://github.com/Rimcheb/Resume_reviewer/pull/146) |
| End my session | Log out using the navigation bar in both windows. Requesting Account now redirects to login. | [#49](https://github.com/Rimcheb/Resume_reviewer/pull/49), [#113](https://github.com/Rimcheb/Resume_reviewer/pull/113) |

## Survey requests

Use another fresh applicant or a separate run when a check needs an additional
post. Some scenarios need a third fictional member. These are technical tests.

| Request | Acceptance check | Implementation |
|---|---|---|
| [#82](https://github.com/Rimcheb/Resume_reviewer/issues/82) · Structure a review | Leave one section blank. The form identifies the problem and keeps the other answers. Fill all four to continue. | [#95](https://github.com/Rimcheb/Resume_reviewer/pull/95) |
| [#73](https://github.com/Rimcheb/Resume_reviewer/issues/73) · Allow time to read | Open as Casey. The form shows a five-minute minimum and a 15-minute target. An early submission fails. Submit once the minimum passes. | [#97](https://github.com/Rimcheb/Resume_reviewer/pull/97) |
| [#87](https://github.com/Rimcheb/Resume_reviewer/issues/87) · Point to a line | Select the second line. Both people should see its number and quoted text after posting. | [#101](https://github.com/Rimcheb/Resume_reviewer/pull/101) |
| [#83](https://github.com/Rimcheb/Resume_reviewer/issues/83) · Flag pressure to exaggerate | Jordan flags a peer comment, reloads, then removes the flag. The reviewer cannot set that flag on their own advice. | [#96](https://github.com/Rimcheb/Resume_reviewer/pull/96) via [#55](https://github.com/Rimcheb/Resume_reviewer/pull/55) |
| [#84](https://github.com/Rimcheb/Resume_reviewer/issues/84) · Mark advice used | Jordan selects **I used this** and checks Casey’s applied count. Undo the mark and verify that the count falls. | [#98](https://github.com/Rimcheb/Resume_reviewer/pull/98) |
| [#85](https://github.com/Rimcheb/Resume_reviewer/issues/85) · Understand scores | Rate helpfulness and specificity separately. Below three ratings of a kind, expect a count. At three, verify each percentage against its own votes. | [#99](https://github.com/Rimcheb/Resume_reviewer/pull/99) |
| [#86](https://github.com/Rimcheb/Resume_reviewer/issues/86) · Compare reviews | Add a second structured review from another member. Compare the corresponding sections side by side. Owner follow-ups should stay out of the comparison. | [#100](https://github.com/Rimcheb/Resume_reviewer/pull/100) via [#136](https://github.com/Rimcheb/Resume_reviewer/pull/136) |
| [#88](https://github.com/Rimcheb/Resume_reviewer/issues/88) · Find relevant requests | Casey selects a field in Account. Matching entries come first on unfiltered Browse. Other fields are still visible. Check Casey’s profile too. | [#102](https://github.com/Rimcheb/Resume_reviewer/pull/102), [#119](https://github.com/Rimcheb/Resume_reviewer/pull/119) |
| [#89](https://github.com/Rimcheb/Resume_reviewer/issues/89) · Control visibility | Jordan makes an entry private. It disappears from Browse. Casey can view it after opening its link while signed in. Rotate the link and verify that the old link and grant fail. | [#103](https://github.com/Rimcheb/Resume_reviewer/pull/103) |
| [#90](https://github.com/Rimcheb/Resume_reviewer/issues/90) · Reserve a review | **Pending on main.** The proposed check is a 48-hour reservation, automatic return to the feed after expiry and an on-time score. Do not demonstrate these as shipped. | [#104](https://github.com/Rimcheb/Resume_reviewer/pull/104) merged into a feature branch only |
| [#91](https://github.com/Rimcheb/Resume_reviewer/issues/91) · Earn another post | After using the first post, Jordan needs a qualifying review of someone else’s résumé to post again. Two reviews on that same résumé must not earn two credits. | [#105](https://github.com/Rimcheb/Resume_reviewer/pull/105) |
