# Security Policy

## Supported Versions

Tride does not publish versioned releases yet. Security fixes target the
default branch until a release policy exists.

## Reporting a Vulnerability

Please do not open a public issue for suspected vulnerabilities.

Use GitHub private vulnerability reporting if it is enabled for the repository.
If it is not enabled yet, contact the repository owner through the same private
channel used to get repository access.

Include:

- affected commit or deployed environment
- clear reproduction steps
- expected impact
- relevant logs with secrets redacted

## Secret Handling

Never commit real `.env` files, OAuth client secrets, service-account keys,
API keys, Terraform state files, or database dumps. Rotate any credential that
was committed to Git history before making the repository public.

Before publishing or cutting a release, run a Git history scan:

```bash
gitleaks detect --source . --redact --verbose
```
