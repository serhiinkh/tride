# Security Policy

## Supported Versions

Security fixes are made for the newest
[release](https://github.com/serhiinkh/tride/releases). They are first merged to the default
branch and then published as a new version. Older versions get no fixes, so please update.

## Reporting a Vulnerability

Please do not open a public issue for suspected vulnerabilities.

Open the **Security** tab of the repository on GitHub and choose **Report a vulnerability**.
Only the maintainers can see the report.

Include:

- the version or commit, and whether Tride runs locally or in Google Cloud
- clear reproduction steps
- expected impact
- relevant logs with secrets redacted

## Secret Handling

Never commit real `.env` files, OAuth client secrets, service-account keys,
API keys, Terraform state files, or database dumps. Rotate any credential that
was committed to Git history.

Before publishing or cutting a release, run a Git history scan:

```bash
gitleaks detect --source . --redact --verbose
```
