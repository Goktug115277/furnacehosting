# Security Policy

## Supported Versions

Security updates are provided for the latest release of Furnace Hosting on the `main` branch.

## Reporting a Vulnerability

If you discover a security vulnerability in Furnace Hosting, its tunneling client, remote panel relay, or release artifacts:

1. Open a private security advisory via GitHub Security Advisories on https://github.com/Goktug115277/furnacehosting/security/advisories/new, or
2. Open an issue on https://github.com/Goktug115277/furnacehosting/issues without posting exploit payloads publicly.

We review reports promptly and publish fixes through transparent open-source commits and automated CI/CD releases.

## Release Integrity

- Official Windows installers are built automatically via GitHub Actions (`.github/workflows/release.yml`).
- Free code signing provided by [SignPath.io](https://signpath.io/), certificate by [SignPath Foundation](https://signpath.org/). See [CODE_SIGNING_POLICY.md](CODE_SIGNING_POLICY.md) for details.
