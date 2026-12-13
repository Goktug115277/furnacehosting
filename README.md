# Furnace Hosting

A lightweight, self-hosted **Minecraft Server Control Panel** for Windows — create, manage, and share your Minecraft servers with friends in minutes without router port-forwarding.

## Download (Windows)

- **[Download FurnaceHosting_Setup.exe (Latest Release)](https://github.com/Goktug115277/furnacehosting/releases/latest/download/FurnaceHosting_Setup.exe)**

> Supports Windows 10 / 11 (64-bit).

---

## Features

- **Zero Port-Forwarding (Built-in `furnacemc.xyz` Tunnel):** Pure-Python `asyncio` tunnel with custom `<subdomain>.furnacemc.xyz` addresses — no external binaries, no browser verification, no router port-forwarding.
- **Multi-Software Support:** Create and manage Paper, Purpur, Vanilla, Fabric, or Forge servers (Minecraft `1.19` – `26.4`, auto-latest supported).
- **Simple Voice Chat Support:** Detects Simple Voice Chat and lets you configure `port` and `voice_host` directly into `voicechat-server.properties`.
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
