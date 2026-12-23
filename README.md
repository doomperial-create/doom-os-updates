# DOOM OS Updates

Fertige, signierte Dateien fuer **DOOM Update**. Hier liegt kein Quellcode.

- `latest.txt` beschreibt die neueste Version: Neuerungen, Dateien mit Groesse und SHA-256,
  und am Ende eine Ed25519-Signatur. DOOM OS installiert nur, wenn die Signatur stimmt.
- `files/VERSION/...` enthaelt Kernel und Programme dieser Version.

Erstellt mit `tools/publish_update.py` aus dem DOOM-OS-Repo.

## Neben Debian installieren (Dual-Boot)

```sh
wget https://raw.githubusercontent.com/doomperial-create/doom-os-updates/main/installieren.py
python3 installieren.py pruefen           # passt dieser Rechner? Aendert nichts
sudo python3 installieren.py              # installieren
sudo python3 installieren.py entfernen    # wieder entfernen
```

Es wird nichts partitioniert: DOOM OS bekommt eine Datei auf der ext4-Partition und einen Eintrag im Startmenue (GRUB).
Secure Boot muss aus sein.
