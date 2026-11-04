# Security Policy

## Supported versions
Only the latest commit on `master` is supported.

## Reporting a vulnerability
Please do not open a public issue for security problems.
Report privately via GitHub's "Report a vulnerability" button
(Security tab → Advisories), or email [your-email].

Include: a description, steps to reproduce, and potential impact.
You can expect an acknowledgement within 7 days.

## Scope
Of particular interest: the credential vault (`app/auth/`), session handling,
and the SSE endpoints. Never commit real API keys; use `.env` (git-ignored).
