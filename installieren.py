#!/usr/bin/env python3
"""DOOM OS neben Debian (oder einem anderen Linux mit GRUB) installieren.

    python3 installieren.py pruefen          nur nachsehen, ob dieser Rechner passt (aendert nichts)
    sudo python3 installieren.py             installieren
    sudo python3 installieren.py entfernen   DOOM OS wieder entfernen

Es wird nichts partitioniert. DOOM OS bekommt eine einzige grosse Datei, /doom-os/doom-os.disk, und
einen Eintrag im Startmenue (GRUB). Mehr aendert dieses Skript am Rechner nicht."""
import argparse, array, fcntl, glob, hashlib, os, re, shutil, signal, struct, subprocess, sys, tempfile, time, urllib.request

QUELLE = 'https://raw.githubusercontent.com/doomperial-create/doom-os-updates/main/'
SCHLUESSEL = bytes.fromhex('48ad2fa9c66335392ec7e5d674534e9546c75b2b21f9195dec03a0eacd726898')
ORDNER, DATEI = 'doom-os', 'doom-os.disk'
GRUBD = '/etc/grub.d/45_doom_os'
GIB = 1 << 30
# Merkmale von ext4, mit denen der DOOM-Kernel umgehen kann (kernel/src/ext4.c)
EXT4_NEIN = {'meta_bg', 'shared_blocks', 'compression', 'journal_dev', 'mmp', 'ea_inode', 'dirdata', 'bigalloc'}


def rot(t): return '\033[1;31m%s\033[0m' % t if sys.stdout.isatty() else t
def gruen(t): return '\033[1;32m%s\033[0m' % t if sys.stdout.isatty() else t
def gelb(t): return '\033[1;33m%s\033[0m' % t if sys.stdout.isatty() else t


def ende(msg):
    print('\n' + rot('Abgebrochen: ') + msg)
    sys.exit(1)


def lies(p, sonst=''):
    try:
        with open(p) as f:
            return f.read().strip()
    except (OSError, UnicodeDecodeError):
        return sonst


def lauf(*a, **k):
    return subprocess.run(a, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **k)


# ---------------------------------------------------------------- Signatur (Ed25519, RFC 8032)
_p = 2**255 - 19
_d = -121665 * pow(121666, _p - 2, _p) % _p
_l = 2**252 + 27742317777372353535851937790883648493


def _add(P, Q):
    A, B = (P[1] - P[0]) * (Q[1] - Q[0]) % _p, (P[1] + P[0]) * (Q[1] + Q[0]) % _p
    C, D = 2 * P[3] * Q[3] * _d % _p, 2 * P[2] * Q[2] % _p
    E, F, G, H = B - A, D - C, D + C, B + A
    return E * F % _p, G * H % _p, F * G % _p, E * H % _p


def _mul(s, P):
    Q = (0, 1, 1, 0)
    while s:
        if s & 1:
            Q = _add(Q, P)
        P = _add(P, P)
        s >>= 1
    return Q


def _punkt(b):
    y = int.from_bytes(b, 'little')
    sign, y = y >> 255, y & (2**255 - 1)
    x2 = (y * y - 1) * pow(_d * y * y + 1, _p - 2, _p) % _p
    x = pow(x2, (_p + 3) // 8, _p)
    if (x * x - x2) % _p:
        x = x * pow(2, (_p - 1) // 4, _p) % _p
    if (x * x - x2) % _p or y >= _p:
        raise ValueError
    if x & 1 != sign:
        x = _p - x
    return x, y, 1, x * y % _p


def signatur_ok(sig, msg, pk):
    try:
        A, R = _punkt(pk), _punkt(sig[:32])
        s = int.from_bytes(sig[32:], 'little')
        if s >= _l:
            return False
        h = int.from_bytes(hashlib.sha512(sig[:32] + pk + msg).digest(), 'little') % _l
        gy = 4 * pow(5, _p - 2, _p) % _p
        P, Q = _mul(s, _punkt(gy.to_bytes(32, 'little'))), _add(R, _mul(h, A))
        return not (P[0] * Q[2] - Q[0] * P[2]) % _p and not (P[1] * Q[2] - Q[1] * P[2]) % _p
    except (ValueError, IndexError):
        return False


# ---------------------------------------------------------------- Rechner ansehen
def pci():
    for d in sorted(glob.glob('/sys/bus/pci/devices/*')):
        try:
            yield int(lies(d + '/class'), 16), int(lies(d + '/vendor'), 16), int(lies(d + '/device'), 16)
        except ValueError:
            pass


INTEL_NETZ = {int(x, 16) for x in '''100e 100f 1004 100c 1015 1008 1009 100d 1010 1011 1013 1019 1026 1076 1078 107c 105e 107d
107e 107f 108b 108c 109a 10a4 10b9 10bc 10d3 10f6 150c 1049 104a 104b 104c 104d 10bd 10bf 10c0 10c2 10c3 10c4 10c5 10cb 10cc 10cd
10ce 10de 10df 10e5 10f5 294c 1501 1525 10ea 10eb 10ef 10f0 1502 1503 153a 153b 155a 1559 15a0 15a1 15a2 15a3 156f 1570 15b7 15b8
15b9 15d7 15d8 15e3 15d6 15bd 15be 15bb 15bc 15df 15e0 15e1 15e2 0d4e 0d4f 0d4c 0d4d 0d53 0d55 15fb 15fc 15f9 15fa 15f4 15f5 1a1e
1a1f 1a1c 1a1d 550a 550b 550c 550d 550e 550f 5510 5511 0dc5 0dc6 0dc7 0dc8 57a0 57a1 57b3 57b4 57b5 57b6 57b7 57b8 57b9 57ba'''.split()}
REALTEK_NETZ = {0x8168, 0x8161, 0x8162, 0x8136, 0x8167, 0x8169, 0x8125, 0x3000}


def eingaben():
    """(Name, Weg) der Tastaturen und Touchpads"""
    tast, maus = [], []
    for blk in lies('/proc/bus/input/devices').split('\n\n'):
        n = re.search(r'N: Name="(.*)"', blk)
        ph = re.search(r'P: Phys=(.*)', blk)
        h = re.search(r'H: Handlers=(.*)', blk)
        bus = re.search(r'I: Bus=(\w+)', blk)
        if not n or not h or not bus:
            continue
        weg = {'0011': 'PS/2', '0003': 'USB', '0018': 'I2C', '001d': 'SMBus', '0005': 'Bluetooth'}.get(bus[1], '')
        if not weg:
            continue
        ev = re.search(r'B: EV=(\w+)', blk)
        if 'mouse' in h[1]:
            maus.append((n[1], weg))
        elif 'kbd' in h[1] and 'leds' in h[1] and ev and int(ev[1], 16) >= 0x120013:
            tast.append((n[1], weg))
    return tast, maus


class Ergebnis:
    def __init__(self):
        self.stopp, self.hinweis = [], []

    def ok(self, t): print('  ' + gruen('ok ') + '  ' + t)

    def warn(self, t):
        print('  ' + gelb('!  ') + '  ' + t)
        self.hinweis.append(t)

    def nein(self, t):
        print('  ' + rot('nein') + ' ' + t)
        self.stopp.append(t)


def secure_boot():
    for p in glob.glob('/sys/firmware/efi/efivars/SecureBoot-*'):
        try:
            with open(p, 'rb') as f:
                return f.read()[4:5] == b'\x01'
        except OSError:
            pass
    return False


def grub_ordner():
    for d in ('/boot/grub', '/boot/grub2'):
        if os.path.exists(d + '/grub.cfg') or os.path.isdir(d):
            return d
    return None


def ziel(pfad, e):
    """Dateisystem pruefen, auf dem die Datei liegen soll -> Einhaengepunkt oder None"""
    r = lauf('findmnt', '-no', 'TARGET,SOURCE,FSTYPE', '-T', pfad)
    teile = r.stdout.split()
    if r.returncode or len(teile) < 3:
        e.nein('Dateisystem von %s nicht erkannt' % pfad)
        return None
    mnt, dev, typ = teile[0], teile[1], teile[2]
    if typ != 'ext4':
        e.nein('%s liegt auf %s. DOOM OS braucht eine ext4-Partition.' % (mnt, typ))
        return None
    dev = os.path.realpath(dev)
    art = lauf('lsblk', '-no', 'TYPE', dev).stdout.split()
    art = art[0] if art else '?'
    if art not in ('part', 'disk'):
        e.nein('%s liegt auf "%s" (%s): verschluesselte oder LVM-Laufwerke kann DOOM OS noch nicht lesen.' % (mnt, art, dev))
        return None
    if 'mmcblk' in dev:
        e.nein('%s liegt auf einem eMMC- oder SD-Speicher, dafuer hat DOOM OS noch keinen Treiber.' % mnt)
        return None
    if not re.match(r'/dev/(nvme|sd|vd|hd)', dev):
        e.nein('Laufwerk %s wird nicht unterstuetzt.' % dev)
        return None
    uuid = lauf('findmnt', '-no', 'UUID', '-T', pfad).stdout.strip()
    if os.geteuid() == 0:
        t = lauf('dumpe2fs', '-h', dev).stdout
        m = re.search(r'Filesystem features:\s*(.*)', t)
        b = re.search(r'Block size:\s*(\d+)', t)
        if not m or not b:
            e.nein('Eigenschaften von %s nicht lesbar (dumpe2fs)' % dev)
            return None
        schlecht = EXT4_NEIN & set(m[1].split())
        if schlecht or b[1] != '4096':
            e.nein('ext4 auf %s nutzt etwas, das DOOM OS nicht kennt: %s' % (dev, ', '.join(schlecht) or 'Blockgroesse ' + b[1]))
            return None
        if 'with errors' in t:
            e.nein('Das Dateisystem auf %s meldet Fehler. Bitte zuerst reparieren (fsck).' % dev)
            return None
        if not uuid:
            u = re.search(r'Filesystem UUID:\s*(\S+)', t)
            uuid = u[1] if u else ''
    e.ok('%s (%s, ext4) auf %s' % (mnt, lies('/sys/class/block/%s/../device/model' % os.path.basename(dev), 'Laufwerk'), dev))
    return {'mnt': mnt, 'dev': dev, 'uuid': uuid}


def pruefen(pfad):
    e = Ergebnis()
    print('DOOM OS: passt dieser Rechner?')
    print('  Geraet: %s %s' % (lies('/sys/class/dmi/id/sys_vendor', '?'), lies('/sys/class/dmi/id/product_name')))
    if os.uname().machine != 'x86_64':
        e.nein('Prozessor %s, DOOM OS braucht 64-Bit-Intel oder -AMD' % os.uname().machine)
    ram = int(re.search(r'MemTotal:\s+(\d+)', lies('/proc/meminfo'))[1]) // 1024
    (e.ok if ram >= 1900 else e.warn)('%d MiB Arbeitsspeicher%s' % (ram, '' if ram >= 1900 else ', fuer Chrome sind 2 GiB noetig'))
    uefi = os.path.isdir('/sys/firmware/efi')
    e.ok('Start ueber %s' % ('UEFI' if uefi else 'BIOS'))
    if uefi and secure_boot():
        e.nein('Secure Boot ist an. Schalte es im BIOS-Menue aus (beim Einschalten F1, F2 oder Entf druecken, '
               'Security > Secure Boot > Disabled). Debian startet danach ganz normal weiter.')
    g = grub_ordner()
    if not g:
        e.nein('Startmenue GRUB nicht gefunden')
    else:
        art = 'x86_64-efi' if uefi else 'i386-pc'
        fehlt = [m for m in ('loopback', 'fat', 'part_msdos', 'part_gpt', 'ext2', 'multiboot2', 'search_fs_uuid')
                 if not any(os.path.exists('%s/%s/%s.mod' % (b, art, m)) for b in (g, '/usr/lib/grub'))]
        if fehlt:
            e.nein('GRUB fehlen Teile: ' + ', '.join(fehlt))
        else:
            e.ok('Startmenue GRUB')
    z = ziel(pfad, e)
    klassen = list(pci())
    if any(v == 0x8086 and c >> 8 == 0x0104 for c, v, d in klassen):
        e.nein('Die SSD haengt am Intel-RAID-Modus (RST/VMD). Stelle im BIOS-Menue den Speicher auf AHCI/NVMe um.')
    if not any(c == 0x0C0330 for c, v, d in klassen):
        e.warn('Kein USB-Controller vom Typ xHCI: USB-Geraete gehen nicht')
    tast, maus = eingaben()
    if any(w == 'PS/2' for n, w in tast):
        e.ok('Eingebaute Tastatur')
    elif any(w == 'USB' for n, w in tast):
        e.ok('USB-Tastatur')
    else:
        e.warn('Eingebaute Tastatur wird wohl nicht gehen. Halte eine USB-Tastatur bereit')
    pads = [n for n, w in maus if w == 'I2C']
    if pads and not any(w in ('PS/2', 'SMBus') for n, w in maus):
        e.warn('Touchpad (%s) haengt an I2C, dafuer fehlt noch ein Treiber. Nimm eine USB-Maus' % pads[0])
    elif any(w in ('PS/2', 'SMBus') for n, w in maus):
        e.ok('Touchpad oder Zeigestift ueber PS/2 (einfache Bewegungen und Klicks)')
    netz = [(v, d) for c, v, d in klassen if c >> 8 == 0x0200]
    if any((v == 0x8086 and d in INTEL_NETZ) or (v == 0x10EC and d in REALTEK_NETZ) or (v == 0x1022 and d in (0x2000, 0x2001)) for v, d in netz):
        e.ok('Netzwerkkarte fuer Kabel')
    elif netz:
        e.warn('Fuer die Netzwerkkarte [%04x:%04x] fehlt ein Treiber. USB-Tethering vom Handy geht trotzdem' % netz[0])
    funk = [(v, d) for c, v, d in klassen if c >> 8 == 0x0280]
    if any(v == 0x8086 for v, d in funk):
        e.ok('Intel-WLAN (Netz in DOOM OS ueber das Funk-Symbol in der Leiste waehlen)')
    elif funk:
        e.warn('Fuer die WLAN-Karte [%04x:%04x] fehlt ein Treiber. Internet geht ueber Kabel oder USB-Tethering vom Handy' % funk[0])
    print()
    if e.stopp:
        print(rot('So geht es noch nicht') + ', siehe "nein" oben.')
    else:
        print(gruen('Dieser Rechner passt.'))
    return e, z


# ---------------------------------------------------------------- Dateien holen
def holen(quelle, name):
    if not re.match(r'https?://', quelle):
        with open(os.path.join(quelle, name), 'rb') as f:
            return f.read()
    with urllib.request.urlopen(quelle + name, timeout=60) as r:
        return r.read()


def paket(quelle):
    """neueste Version laden und pruefen -> (Version, {Pfad: Inhalt})"""
    try:
        roh = holen(quelle, 'latest.txt')
    except OSError as x:
        ende('Keine Verbindung zum Update-Server (%s)' % x)
    i = roh.rfind(b'\nsig=') + 1
    if i <= 0 or not signatur_ok(bytes.fromhex(roh[i + 4:].decode().strip()), roh[:i], SCHLUESSEL):
        ende('Die Signatur der Version stimmt nicht. Es wurde nichts veraendert.')
    text = roh[:i].decode('latin-1')
    version = re.search(r'^version=(.*)$', text, re.M)[1].strip()
    dateien = {}
    liste = re.findall(r'^file=(\S+) (\d+) ([0-9a-f]{64})', text, re.M)
    if not any(p == 'boot/doomboot' for p, _, _ in liste):
        ende('Version %s kann noch nicht neben anderen Systemen starten. Es braucht mindestens 1.0.0.' % version)
    for p, n, h in liste:
        if not p.startswith('boot/') or '..' in p:
            ende('Unerwarteter Pfad in der Version: ' + p)
        print('  lade %s' % p)
        try:
            d = holen(quelle, 'files/%s/%s' % (version, p))
        except OSError as x:
            ende('%s laesst sich nicht laden (%s)' % (p, x))
        if len(d) != int(n) or hashlib.sha256(d).hexdigest() != h:
            ende('Pruefsumme von %s stimmt nicht. Es wurde nichts veraendert.' % p)
        dateien[p] = d
    return version, dateien


# ---------------------------------------------------------------- Festplatten-Datei
def fat32(groesse):
    """MBR und leeres FAT32 ab 1 MiB -> Liste (Position, Bytes). Der Rest der Datei ist null."""
    start, sekt = 2048, groesse // 512 - 2048
    spc = 8 if groesse <= 8 * GIB else 16 if groesse <= 16 * GIB else 32 if groesse <= 32 * GIB else 64
    res = 32
    fat = ((sekt - res) // spc + 2 + 127) // 128
    res += -(res + 2 * fat) % 128                       # Daten beginnen an einer runden Stelle
    mbr = bytearray(512)
    mbr[440:444] = b'DOOM'
    mbr[446:462] = struct.pack('<B3sB3sII', 0x80, b'\xfe\xff\xff', 0x0C, b'\xfe\xff\xff', start, sekt)
    mbr[510:512] = b'\x55\xaa'
    b = bytearray(512)
    b[0:11] = b'\xeb\x58\x90DOOMOS  '
    struct.pack_into('<HBHBHHBHHHII', b, 11, 512, spc, res, 2, 0, 0, 0xF8, 0, 63, 255, start, sekt)
    struct.pack_into('<IHHIHH', b, 36, fat, 0, 0, 2, 1, 6)
    b[64], b[66] = 0x80, 0x29
    b[67:71] = os.urandom(4)
    b[71:82], b[82:90] = b'DOOM_OS    ', b'FAT32   '
    b[510:512] = b'\x55\xaa'
    info = bytearray(512)
    info[0:4], info[484:488], info[510:512] = b'RRaA', b'rrAa', b'\x55\xaa'
    info[488:496] = b'\xff' * 8
    kopf = struct.pack('<III', 0x0FFFFFF8, 0x0FFFFFFF, 0x0FFFFFFF)
    label = b'DOOM_OS    \x08' + bytes(20)
    o = lambda s: (start + s) * 512
    return [(0, mbr), (o(0), b), (o(1), info), (o(6), b), (o(7), info), (o(res), kopf), (o(res + fat), kopf), (o(res + 2 * fat), label)]


def stuecke(fd):
    """FIEMAP: Liegt die Datei lueckenlos und fertig beschrieben auf der Platte? -> Anzahl Stuecke"""
    pos, anz, groesse = 0, 0, os.fstat(fd).st_size
    while pos < groesse:
        buf = array.array('B', struct.pack('=QQIIII', pos, groesse - pos, 1, 0, 256, 0) + bytes(256 * 56))
        fcntl.ioctl(fd, 0xC020660B, buf, True)
        n = struct.unpack_from('=I', buf, 20)[0]
        if not n:
            return 0
        for i in range(n):
            log, phy, lang, _, _, fl = struct.unpack_from('=QQQQQI', buf, 32 + i * 56)
            if log != pos or fl & ~1 & ~0x1000:         # Luecke, unbeschrieben, geteilt, verschluesselt ...
                return 0
            pos += lang
            anz += 1
    return anz


def datei_anlegen(pfad, groesse):
    fd = os.open(pfad, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.posix_fallocate(fd, 0, groesse)
        null, pos, t = bytes(8 << 20), 0, 0
        while pos < groesse:                            # wirklich schreiben: reservierte Bloecke genuegen nicht
            pos += os.pwrite(fd, null[:groesse - pos], pos)
            if time.time() - t > 0.5:
                t = time.time()
                os.fdatasync(fd)
                print('\r  %3d %%' % (pos * 100 // groesse), end='', flush=True)
        for o, d in fat32(groesse):
            os.pwrite(fd, d, o)
        os.fsync(fd)
        print('\r  100 %')
        return fd
    except BaseException:
        os.close(fd)
        raise


def grub_neu():
    if shutil.which('update-grub'):
        r = lauf('update-grub')
    else:
        r = lauf(shutil.which('grub2-mkconfig') or 'grub-mkconfig', '-o', grub_ordner() + '/grub.cfg')
    return r.returncode == 0, r.stdout


EINTRAG = '''#!/bin/sh
# DOOM OS im Startmenue. Angelegt von installieren.py, entfernen mit: installieren.py entfernen
[ -f "%(datei)s" ] || exit 0
eintrag() {
cat <<EOF
menuentry "$1" --class doom {
    insmod part_gpt
    insmod part_msdos
    insmod ext2
    insmod fat
    insmod loopback
    search --no-floppy --fs-uuid --set=root %(uuid)s
    # Mit TPM wuerde GRUB die ganze Datei auf einmal laden, um sie zu messen: Arbeitsspeicher erschoepft
    rmmod tpm
    loopback doomdisk /%(ordner)s/%(name)s
    set doom=doomdisk,msdos1
    set doom_alt=$2
    source (\\$doom)/boot/doom.grub
}
EOF
}
eintrag "DOOM OS" 0
echo 'submenu "DOOM OS (weitere Optionen)" {'
eintrag "DOOM OS, vorherige Version" 1
echo '}'
'''


def installieren(a):
    if os.geteuid():
        ende('Bitte mit sudo starten: sudo python3 %s' % sys.argv[0])
    e, z = pruefen(a.ort)
    if e.stopp or not z:
        ende('Es wurde nichts veraendert.')
    if not z['uuid']:
        ende('Die Partition hat keine Kennung (UUID). Es wurde nichts veraendert.')
    ordner = os.path.join(z['mnt'], ORDNER)
    datei = os.path.join(ordner, DATEI)
    if os.path.exists(ordner):
        ende('%s gibt es schon. Updates holt DOOM OS selbst (App "DOOM Update"). '
             'Startet es nicht: sudo python3 %s reparieren. '
             'Fuer eine Neuinstallation zuerst: sudo python3 %s entfernen' % (ordner, sys.argv[0], sys.argv[0]))
    frei = shutil.disk_usage(z['mnt']).free
    reserve = 10 * GIB if not a.test else 0
    moeglich = (frei - reserve) // GIB
    if a.groesse:
        gb = a.groesse
    else:
        gb = 64 if moeglich >= 200 else 32 if moeglich >= 64 else 16
    if gb < (1 if a.test else 8) or gb > 1024 or gb > moeglich:
        ende('Zu wenig Platz: frei sind %d GB, %d GB sollen fuer das andere System uebrig bleiben, DOOM OS will %d GB '
             '(kleiner geht mit --groesse 8).' % (frei // GIB, reserve // GIB, gb))
    print('\nDas passiert jetzt:')
    print('  1. Datei %s mit %d GB anlegen (frei sind %d GB)' % (datei, gb, frei // GIB))
    print('  2. Eintrag "DOOM OS" ins Startmenue aufnehmen (%s)' % GRUBD)
    print('Partitionen und deine Dateien werden nicht angefasst.')
    if not a.ja and input('\nWeiter? [j/N] ').strip().lower() not in ('j', 'ja', 'y', 'yes'):
        ende('Es wurde nichts veraendert.')
    print('\nLade DOOM OS ...')
    version, dateien = paket(a.quelle)
    fd, mnt, eingehaengt = -1, None, False
    try:
        os.mkdir(ordner, 0o755)
        print('Lege die Datei an ...')
        fd = datei_anlegen(datei, gb * GIB)
        n = stuecke(fd)
        if not n:
            raise RuntimeError('die Datei liegt nicht lueckenlos auf der Platte')
        print('  %d Stueck%s auf der Platte' % (n, '' if n == 1 else 'e'))
        print('Kopiere DOOM OS %s ...' % version)
        mnt = tempfile.mkdtemp(prefix='doom-os-')
        r = lauf('mount', '-t', 'vfat', '-o', 'loop,offset=1048576', datei, mnt)
        if r.returncode:
            raise RuntimeError('Einhaengen fehlgeschlagen: ' + r.stdout.strip())
        eingehaengt = True
        for d in ('Programme', 'Dokumente', 'Bilder', 'Musik', 'Downloads', 'System'):
            os.mkdir(os.path.join(mnt, d))
        for p, d in dateien.items():
            for q in [p] + (['Programme/' + os.path.basename(p)] if p.startswith('boot/programme/') else []):
                os.makedirs(os.path.dirname(os.path.join(mnt, q)), exist_ok=True)
                with open(os.path.join(mnt, q), 'wb') as f:
                    f.write(d)
        shutil.copy(os.path.join(mnt, 'boot/kernel'), os.path.join(mnt, 'boot/kernel.alt'))
        os.sync()
        r = lauf('umount', mnt)
        if r.returncode:
            raise RuntimeError('Aushaengen fehlgeschlagen: ' + r.stdout.strip())
        eingehaengt = False
        os.fsync(fd)
        if not stuecke(fd):
            raise RuntimeError('die Datei liegt nicht lueckenlos auf der Platte')
        os.close(fd)
        fd = -1
        lauf('chattr', '+i', datei)                     # schuetzt vor versehentlichem Loeschen und Defragmentieren
        with open(os.path.join(ordner, 'LIESMICH.txt'), 'w') as f:
            f.write('In doom-os.disk wohnt DOOM OS. Bitte nicht verschieben, veraendern oder loeschen.\n'
                    'Entfernen: sudo python3 installieren.py entfernen\n')
        print('Trage DOOM OS ins Startmenue ein ...')
        with open(GRUBD, 'w') as f:
            f.write(EINTRAG % {'datei': datei, 'uuid': z['uuid'], 'ordner': ORDNER, 'name': DATEI})
        os.chmod(GRUBD, 0o755)
        gut, text = grub_neu()
        if not gut or '%s/%s' % (ORDNER, DATEI) not in lies(grub_ordner() + '/grub.cfg'):
            raise RuntimeError('Das Startmenue liess sich nicht erneuern:\n' + text)
    except BaseException as x:
        print('\n' + rot('Fehler: ') + (str(x) or type(x).__name__) + '\nIch mache alles rueckgaengig ...')
        if eingehaengt:
            lauf('umount', mnt)
        if fd >= 0:
            os.close(fd)
        weg(datei, ordner)
        if os.path.exists(GRUBD):
            os.remove(GRUBD)
            grub_neu()
        ende('DOOM OS wurde nicht installiert.')
    finally:
        if mnt and os.path.isdir(mnt) and not os.path.ismount(mnt):
            os.rmdir(mnt)
    os.sync()
    print('\n' + gruen('Fertig!') + ' DOOM OS %s ist installiert.' % version)
    print('Starte den Rechner neu und waehle im Startmenue "DOOM OS".')
    std = lies('/etc/default/grub')
    if re.search(r'^GRUB_TIMEOUT=0', std, re.M) or re.search(r'^GRUB_TIMEOUT_STYLE=hidden', std, re.M):
        print(gelb('Hinweis:') + ' Dein Startmenue ist versteckt. Halte beim Einschalten Umschalt oder Esc gedrueckt.')
    print('Wichtig: Debian immer richtig herunterfahren oder neu starten, nicht in den Ruhezustand schicken. '
          'Sonst laesst DOOM OS die Platte zur Sicherheit in Ruhe.')


def reparieren(a):
    """Eintraege von 1.1.0 und aelter kennen "rmmod tpm" noch nicht."""
    if os.geteuid():
        ende('Bitte mit sudo starten: sudo python3 %s reparieren' % sys.argv[0])
    alt = lies(GRUBD)
    if 'loopback doomdisk' not in alt:
        ende('DOOM OS steht hier nicht im Startmenue.')
    if 'rmmod tpm' not in alt:
        with open(GRUBD, 'w') as f:
            f.write(re.sub(r'^ *loopback doomdisk', r'    rmmod tpm\n\g<0>', alt, flags=re.M) + '\n')
    gut, text = grub_neu()
    if not gut:
        ende('Das Startmenue liess sich nicht erneuern:\n' + text)
    print(gruen('Der Eintrag im Startmenue ist auf dem neuesten Stand.'))


def weg(datei, ordner):
    if os.path.exists(datei):
        lauf('chattr', '-i', datei)
        os.remove(datei)
    p = os.path.join(ordner, 'LIESMICH.txt')
    if os.path.exists(p):
        os.remove(p)
    if os.path.isdir(ordner):
        try:
            os.rmdir(ordner)
        except OSError:
            print('  %s bleibt stehen: darin liegen noch andere Dateien' % ordner)


def entfernen(a):
    if os.geteuid():
        ende('Bitte mit sudo starten: sudo python3 %s entfernen' % sys.argv[0])
    m = re.search(r'^\[ -f "(.*)" \]', lies(GRUBD), re.M)
    datei = m[1] if m else os.path.join(lauf('findmnt', '-no', 'TARGET', '-T', a.ort).stdout.strip() or '/', ORDNER, DATEI)
    if not os.path.exists(os.path.dirname(datei)) and not os.path.exists(GRUBD):
        ende('DOOM OS ist hier nicht installiert.')
    print('Entfernt werden: %s (mit allen Dateien, die du in DOOM OS gespeichert hast) und der Eintrag im Startmenue.' % datei)
    if not a.ja and input('Wirklich entfernen? [j/N] ').strip().lower() not in ('j', 'ja', 'y', 'yes'):
        ende('Es wurde nichts veraendert.')
    if os.path.exists(GRUBD):
        os.remove(GRUBD)
    gut, text = grub_neu()                              # erst der Eintrag, dann die Datei
    if not gut:
        print(gelb('Hinweis: ') + 'Das Startmenue liess sich nicht erneuern:\n' + text)
    weg(datei, os.path.dirname(datei))
    print(gruen('DOOM OS ist entfernt.'))


def main():
    p = argparse.ArgumentParser(description='DOOM OS neben Debian installieren')
    p.add_argument('was', nargs='?', default='installieren', choices=['installieren', 'pruefen', 'reparieren', 'entfernen'])
    p.add_argument('--groesse', type=int, metavar='GB', help='Groesse von DOOM OS in GB')
    p.add_argument('--ort', default='/', metavar='ORDNER', help='andere ext4-Partition nehmen, z. B. /home')
    p.add_argument('--ja', action='store_true', help='nicht nachfragen')
    p.add_argument('--quelle', default=QUELLE, help=argparse.SUPPRESS)
    p.add_argument('--test', action='store_true', help=argparse.SUPPRESS)
    a = p.parse_args()
    if a.was == 'pruefen':
        sys.exit(1 if pruefen(a.ort)[0].stopp else 0)
    # Fenster zugemacht oder abgeschossen: genauso aufraeumen wie bei Strg+C
    for sig in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, lambda *_: sys.exit(1))
    {'installieren': installieren, 'reparieren': reparieren, 'entfernen': entfernen}[a.was](a)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        ende('mit Strg+C')
