# Contributing Guide

This document describes how our team works together in this repository. Please read it before opening your first pull request.

## Branches

- `main` always holds working, reviewed code. Nobody pushes to `main` directly.
- Create a new branch for each piece of work, named by type:
  - `feature/<short-description>` (e.g. `feature/login-page`)
  - `fix/<short-description>` (e.g. `fix/preview-spacing`)
  - `design/<short-description>` (e.g. `design/resume-wireframes`)
  - `docs/<short-description>` (e.g. `docs/setup-instructions`)

## Pull requests

1. Keep each PR small and focused on **one** thing. Smaller PRs get reviewed faster and are easier to understand.
2. Fill in the PR template. Someone who only reads the PR should be able to understand what it does and why.
3. Add docstrings and/or tests where applicable.
4. Request a review from at least **one** teammate.
5. Don't merge your own PR until it has at least one approval.
6. If you push new changes after your PR was approved, request a review again. An approval only covers the code that was reviewed, so the latest version must be approved before merging. (Small fixes like typos are the only exception, and should be mentioned in a comment.)
7. Address every review comment before merging, whether it came from a person or an automated tool. Either make the change, or reply explaining why you're keeping it as it is.
8. Use **Squash and merge** to keep the history of `main` clean.

Check the **Python tests** result before merging. If the branch includes a
Dockerfile, also check **Docker build**. See [the CI guide](docs/CI.md) for what
runs automatically and how to investigate failures.

Branch protection on `main` enforces rules 5 and 6: merging requires one approval, and approvals are automatically dismissed when new commits are pushed.

## Reviewing

A good review is specific and actionable. Instead of "looks good" or "this is wrong", explain *what* to change and *why*. Point to the line, suggest an alternative, and ask questions when something is unclear.

Try to review requested PRs within 48 hours so nobody stays blocked.

## Issues and the project board

- All planned work lives as issues on the GitHub Project board.
- Assign yourself to an issue before you start it, so two people don't do the same work.
- Link your PR to its issue (`Closes #<number>` in the PR description).

## Test fixtures

Use `DiscussionFixture` from [tests/helpers.py](tests/helpers.py) before
`unittest.TestCase` in the base classes. It provides separate owner and peer
clients, a résumé and a comment. Use `self.rate_comment()` for an owner rating.
Call `super().setUp()` if you add setup. For the schema 2 example, call
`upgrade_sample(self)` on a separate test case. It builds a new temporary
file and returns the path to its original backup.

## Releases (MVPs)

Each MVP is tagged on `main` (`mvp-1`, `mvp-2`, `mvp-3`) once the team agrees it's ready.

## Routes and permissions

When a route or access rule changes, update the [route reference](docs/ROUTES.md)
in the same PR. Run `python -m unittest discover -s tests -p test_routes.py`
to compare both Flask route maps. Add a behavior test for the permission itself.
