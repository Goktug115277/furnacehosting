# Furnace Hosting

A lightweight, self-hosted **Minecraft Server Control Panel** for Windows — create, manage, and share your Minecraft servers with friends in minutes without router port-forwarding.

## Download (Windows & Linux)

- **[Download FurnaceHosting_Setup.exe (Windows 10/11 64-bit)](https://github.com/Goktug115277/furnacehosting/releases/latest/download/FurnaceHosting_Setup.exe)**
- **[Download Linux Snap Package (v1.5.0)](https://github.com/Goktug115277/furnacehosting/releases/download/v1.5.0/furnace-hosting_1.5.0_amd64.snap)**
- **Web Panel:** [furnacehosting.com/panel.html](https://furnacehosting.com/panel.html) • **Live Status:** [furnacehosting.com/status.html](https://furnacehosting.com/status.html)

---

## Features

- **Zero Port-Forwarding (Built-in `furnacemc.xyz` Tunnel):** Pure-Python `asyncio` tunnel with custom `<subdomain>.furnacemc.xyz` addresses — no Playit.gg, no external binaries, no router port-forwarding.
- **14 Official Server Softwares:** Paper, Purpur, Folia, Pufferfish, Spigot, Vanilla, Fabric, Forge, NeoForge, Quilt, Mohist (Hybrid), Arclight (Hybrid), Velocity (Proxy), and Waterfall (Proxy) across Minecraft `1.8.9` – `26.4` with automatic latest release detection.
- **Smart Mod Store & Plugin Store + `.mrpack` Modpacks:** Automatically switches between Mod Store (`mods/`) for modded servers, Plugin Store (`plugins/`) for plugin servers, and dual mode for hybrid servers — plus 1-click starter templates and Modrinth `.mrpack` installer.
- **1-Click Bedrock / Mobile Crossplay:** Official GeyserMC + Floodgate installer directly inside the desktop app and Web Panel.
- **Remote Web Panel, Audit Log & Public Status Page:** Generate 10-digit share codes with granular permissions (`power`, `console`, `files`, `settings`) to manage servers, players, backups, files, and mods/plugins remotely, inspect all remote actions in the local Audit Log, and publish an opt-in live status page.
- **Automation & Discord Webhooks:** Discord Embed alerts (start, stop, crash, players, Anti-Bot IP bans), Idle Auto-Shutdown, and interval/daily Scheduled Tasks (backup, restart, custom command).
- **System Tray, Autostart & Performance Tools:** Background System Tray mode (Windows), OS autostart, automatic 64-bit Java 8–25 downloader, live CPU/RAM/TPS charts, plugin performance profiler, Crash Doctor, Sandboxed File Manager, Anti-Bot IP-flood protection, and auto-update checker.

---

## Run or Build From Source

### Prerequisites
- Windows 10 / 11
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
