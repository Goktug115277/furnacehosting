# Code Signing Policy

Free code signing provided by [SignPath.io](https://signpath.io/), certificate by [SignPath Foundation](https://signpath.org/).

## Project Information

- **Project Name:** Furnace Hosting
- **Repository:** https://github.com/Goktug115277/furnacehosting
- **Website:** https://furnacehosting.com
- **License:** MIT License (OSI-approved, no proprietary code)
- **Privacy Policy:** https://furnacehosting.com/privacy.html

## Team Roles and Security Controls

- **Committers & Maintainers:** `@Goktug115277` (Trovix)
- **Reviewers:** `@Goktug115277` — reviews all code changes, dependency updates, and external pull requests before merging into `main`.
- **Approvers:** `@Goktug115277` — manually reviews and approves release signing requests in SignPath. All maintainer and approver accounts enforce Multi-Factor Authentication (MFA).

## Signing Scope and Build Integrity

- **Signed Artifacts:**
  - `FurnaceHosting.exe` (Windows application executable)
  - `FurnaceHosting_Setup.exe` (Windows Inno Setup installer)
- **CI-Only Automated Builds:** Only binaries built automatically by GitHub Actions (`.github/workflows/release.yml`) from tagged commits (`v*`) on the `main` branch are submitted to SignPath for code signing.
- **No Local Signing:** Binaries built locally on developer machines are never submitted for code signing.
- **Third-Party Components:** Only open-source Python runtime packages (`pywebview`, `psutil`) and standard operating system / Microsoft Edge WebView2 runtime libraries are packaged; no closed-source proprietary third-party binaries are bundled inside signed outputs.

## Privacy and Transparency

Furnace Hosting stores Minecraft server files, worlds, configurations, and logs locally on the user's device. Optional network features (`furnacemc.xyz` tunneling and optional Firebase Remote Web Control Panel) and data handling practices are fully documented in our [Privacy Policy](https://furnacehosting.com/privacy.html).

## Vulnerability Reporting

Security issues and suspected signature or build integrity problems can be reported according to [SECURITY.md](SECURITY.md).
