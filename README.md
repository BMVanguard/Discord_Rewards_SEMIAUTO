# Discord Misiones V4

Automatización semiautomática con interfaz retro para gestionar colas de misiones y recompensas de Discord en Windows, sincronizada con catálogo remoto y respaldo local.

## Novedades de la v4.0.0
- **Catálogo GitHub Wiki en vivo:** sincronización desde `BMVanguard/discord-misiones-wiki/games-wiki.json` con anti-caché (`_ts`) y **15 juegos** catalogados, incluyendo **REPO**, **VALORANT** y **Delta Force**.
- **Ventanas separadas:** visor remoto **Wiki GitHub** (`🌐`) y gestor de **Caché local** (`📂`) desacoplados, más solicitud rápida de juegos por Issue.
- **Reglas de catálogo reforzadas:** prioridad a `exe`, `folder` secundaria y ventana de **16–30 minutos** sobre la base con fuente retro integrada, icono embebido, bandeja del sistema (`pystray`) y control de instancia única (`SingleInstanceMutex`).
- **Compilación más liviana:** build limpio con `PyInstaller` sin arrastrar dependencias sobrantes.

## Descarga rápida (recomendado)
1. Ve a **Releases** y descarga `Discord_Misiones_V4.exe` de la `v4.0.0`.
2. Ejecútalo directamente (no requiere instalar Python ni librerías).

## Uso básico
- **Catálogo y cola:** abre `🌐` para refrescar el catálogo en vivo, manda el juego a la cola y revisa que cree el `.exe` en `Desktop/<folder>` (por ejemplo, `Desktop/Win64`).
- **Caché y diagnóstico:** abre `📂` para inspeccionar `discord_misiones_wiki_cache.json`, forzar sincronización o limpiar caché.
- **Bandeja del sistema:** minimiza al tray sin cortar la cola activa.

## Compilar desde el código fuente
Requisitos: Python en Windows con `customtkinter`, `pystray`, `Pillow`, `psutil` y `pyinstaller`.

```cmd
python -m PyInstaller --noconfirm --onefile --windowed --clean --name "Discord_Misiones_V4" --icon "icono.ico" --add-data "icono.ico;." --add-data "PressStart2P-Regular.ttf;." --collect-all customtkinter --hidden-import pystray._win32 --hidden-import PIL._tkinter_finder --hidden-import psutil Discord_Misiones_V4.py
