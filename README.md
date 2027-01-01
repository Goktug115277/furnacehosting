# Furnace Hosting

A lightweight, self-hosted **Minecraft Server Control Panel** for Windows, macOS, and Linux — create, manage, and share your Minecraft servers with friends in minutes without router port-forwarding.

## Download

### Windows
- **[Get it from Microsoft Store (Recommended — Official Microsoft Signed)](https://apps.microsoft.com/detail/9nnbvw4lhkth)**
- **[Download FurnaceHosting_Setup.exe (Windows 10/11 64-bit)](https://github.com/Goktug115277/furnacehosting/releases/download/v1.5.1/FurnaceHosting_Setup.exe)**

### macOS
- **[Download FurnaceHosting_macOS.dmg](https://github.com/Goktug115277/furnacehosting/releases/download/v1.5.1/FurnaceHosting_macOS.dmg)**

### Linux
- **[Snap Package (.snap)](https://github.com/Goktug115277/furnacehosting/releases/download/v1.5.1/furnace-hosting_1.5.1_amd64.snap)**
- **[Flatpak Bundle (.flatpak)](https://github.com/Goktug115277/furnacehosting/releases/download/v1.5.1/FurnaceHosting_x86_64.flatpak)**
- **[AppImage (.AppImage)](https://github.com/Goktug115277/furnacehosting/releases/download/v1.5.1/FurnaceHosting_x86_64.AppImage)**
- **[Debian / Ubuntu Package (.deb)](https://github.com/Goktug115277/furnacehosting/releases/download/v1.5.1/furnace-hosting_1.5.1_amd64.deb)**

### Mobile Control App & Web
- **[Android (.apk)](https://github.com/Goktug115277/furnacehosting/releases/download/v1.5.0/FurnaceHosting_Android.apk)** • **[iOS (.ipa)](https://github.com/Goktug115277/furnacehosting/releases/download/v1.5.0/FurnaceHosting_iOS.ipa)**
- **Web Panel:** [furnacehosting.com/site/panel.html](https://furnacehosting.com/site/panel.html) • **Live Status:** [furnacehosting.com/site/status.html](https://furnacehosting.com/site/status.html) • **Privacy Policy:** [furnacehosting.com/privacy.html](https://furnacehosting.com/privacy.html)

---

## Features

- **Zero Port-Forwarding (Built-in `furnacemc.xyz` Tunnel):** Pure-Python `asyncio` tunnel with custom `<subdomain>.furnacemc.xyz` addresses — no Playit.gg, no external binaries, no router port-forwarding.
- **14 Official Server Softwares:** Paper, Purpur, Folia, Pufferfish, Spigot, Vanilla, Fabric, Forge, NeoForge, Quilt, Mohist (Hybrid), Arclight (Hybrid), Velocity (Proxy), and Waterfall (Proxy) across Minecraft `1.8.9` – `26.4` with automatic latest release detection.
- **Smart Mod Store & Plugin Store + `.mrpack` Modpacks:** Automatically switches between Mod Store (`mods/`) for modded servers, Plugin Store (`plugins/`) for plugin servers, and dual mode for hybrid servers — plus 1-click starter templates and Modrinth `.mrpack` installer.
- **1-Click Bedrock / Mobile Crossplay:** Official GeyserMC + Floodgate installer directly inside the desktop app and Web Panel.
- **Remote Web Panel, Mobile App, Audit Log & Public Status Page:** Generate 10-digit share codes with granular permissions (`power`, `console`, `files`, `settings`) to manage servers, players, backups, files, and mods/plugins remotely, inspect all remote actions in the local Audit Log, and publish an opt-in live status page.
- **Automation & Discord Webhooks:** Discord Embed alerts (start, stop, crash, players, Anti-Bot IP bans), Idle Auto-Shutdown, and interval/daily Scheduled Tasks (backup, restart, custom command).
- **System Tray, Autostart & Performance Tools:** Background System Tray mode (Windows), OS autostart, automatic 64-bit Java 8–25 downloader, live CPU/RAM/TPS charts, plugin performance profiler, Crash Doctor, Sandboxed File Manager, Anti-Bot IP-flood protection, and auto-update checker.

---

## Run or Build From Source

### Prerequisites
- Windows 10 / 11, macOS 12+, or Linux
- Python 3.11+
- [Inno Setup 6](https://jrsoftware.org/isinfo.php) (optional, only for compiling `FurnaceHosting_Setup.exe`)

### Setup & Run
```powershell
pip install -r requirements.txt
python app.py
```

### Build Executable & Windows Installer
```powershell
python -m PyInstaller FurnaceHosting.spec --noconfirm
iscc setup_script.iss
```

---

## License

Licensed under the [MIT License](LICENSE).
