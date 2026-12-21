# DOOM OS Updates

Fertige, signierte Dateien fuer **DOOM Update**. Hier liegt kein Quellcode.

- `latest.txt` beschreibt die neueste Version: Neuerungen, Dateien mit Groesse und SHA-256,
  und am Ende eine Ed25519-Signatur. DOOM OS installiert nur, wenn die Signatur stimmt.
- `files/VERSION/...` enthaelt Kernel und Programme dieser Version.

Erstellt mit `tools/publish_update.py` aus dem DOOM-OS-Repo.
