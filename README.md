# Furnace Hosting

A lightweight, self-hosted **Minecraft Server Control Panel** for Windows — create, manage, and share your Minecraft servers with friends in minutes without router port-forwarding.

## Download (Windows)

- **[Download FurnaceHosting_Setup.exe (Latest Release)](https://github.com/Goktug115277/furnacehosting/releases/latest/download/FurnaceHosting_Setup.exe)**

> Supports Windows 10 / 11 (64-bit).

---

## Features

- **Zero Port-Forwarding (Playit.gg Integration):** Built-in Playit.gg tunnel management gives your friends a public join address without touching modem/router settings.
- **Multi-Software Support:** Create and manage Paper, Purpur, Vanilla, Fabric, or Forge servers (Minecraft `1.19` – `26.3`).
- **Simple Voice Chat Support:** Automatically detects your Playit.gg UDP tunnel port and writes `port: 24454` and `voice_host` directly into `plugins/voicechat/config.yml`.
- **Plugin Store (Modrinth & CurseForge):** Browse, search, and install compatible plugins with one click.
- **Full Server Management:**
  - Live Console, quick power controls, and resource usage monitor (CPU / RAM)
  - Visual `server.properties` & raw file editor with live Minecraft MOTD color preview
  - Player manager (Online players, OP, Whitelist, Kick, Ban, Gamemode, Teleport)
  - Performance, JVM flags (`Aikar's Flags`, `ZGC`), RAM (`-Xms` / `-Xmx`), and Java auto-detection
  - World size viewer, full `.zip` backups, and world reset
- **Customizable UI:** 5 themes (`Black`, `Dark Gray`, `Midnight Blue`, `Light White`, `OLED Black`) and English / Turkish (`EN` / `TR`) language support with persistent settings.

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
