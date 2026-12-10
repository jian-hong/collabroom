# Security Policy

## Supported Versions

| Version | Supported |
| --- | --- |
| 0.1.x | Yes |

## Reporting a Vulnerability

`collabroom` is a local/LAN demo. Still, please report security issues privately:

1. Open a GitHub Security Advisory on [jian-hong/collabroom](https://github.com/jian-hong/collabroom) if available, or
2. Email `112492415+jian-hong@users.noreply.github.com` with a description, impact, and reproduction steps.

Please do **not** open a public issue for unfixed vulnerabilities that could be exploited on a shared LAN.

## Threat Model (local network)

- Invite codes are 8 characters from a 32-symbol alphabet (about 40 bits). They are a convenience share secret, not a substitute for TLS or authentication.
- Room tokens are HMAC-SHA256 signed. Set `COLLABROOM_SECRET_KEY` when running multiple workers so they share one signing key. If that env var is unset, collabroom writes a shared secret to `.collabroom_secret` next to the SQLite file.
- Uploads are size-capped and stored under a per-room directory with path containment checks.
- The default LLM path is an offline stub that never leaves the process. Bring-your-own-key mode sends prompts to whatever `OPENAI_BASE_URL` you configure.
- Do not expose the server to the public internet without a reverse proxy, TLS, and additional access control.
