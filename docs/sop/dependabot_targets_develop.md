# Dependency updates go to staging first

## What shipped
`target-branch: "develop"` in `.github/dependabot.yml`, so Dependabot's monthly Python update PR is opened against `develop` (staging), not `main` (production).

## Why
With no target set, Dependabot used the default branch, `main`. PR #353 (20 updates, 2027-01-01) would have gone straight to production. Its lint and test checks also failed, so it was closed.

## How
- Only the `pip` entry exists; one line added.
- GitHub reads `dependabot.yml` from the default branch (`main`), so the change takes effect after it is promoted to `main`.
- GitHub limitation: security-update PRs ignore `target-branch` and still open against the default branch.

## Verification
The YAML parses. The behaviour itself can only be seen at the first Dependabot run after promotion.

## Roll back
Remove the `target-branch` line.

## Follow-ups
- Do the library update on `develop` in its own PR and fix what breaks (bcrypt 3 to 5 and SQLAlchemy 2.0 to 2.1 are the ones to test carefully).
- Dependabot alerts are disabled for this repository; the owner can switch them on in the security settings.
