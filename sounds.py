"""Versi e rumori del cane: registrazioni vere (cartella sounds/, licenze in sounds/CREDITS.md) intonate alla razza,
sintesi in Python per quelle che mancano; suonati col player di sistema."""
import math
import os
import random
import shutil
import struct
import subprocess
import sys
import threading
import wave
from pathlib import Path

import dog3d

RATE = 22050
VERSION = 4  # cambiare se si modificano sintesi o registrazioni: rigenera la cache
RECORDED = Path(__file__).with_name("sounds")
# registrazione da usare per razza: i cani grandi abbaiano col vocione, i piccoli con la voce acuta
SOURCE = dict(bark=dict(maremmano="bark_big", golden="bark_big", collie="bark_big", dachshund="bark_small",
                        shiba="bark_small", meticcio="bark_small"))
# intonazione rispetto alla registrazione (>1 più acuto): solo per i versi, non per i rumori
SHIFT = dict(maremmano=0.92, golden=1.0, collie=1.1, dachshund=1.0, shiba=1.08, meticcio=1.04)
VOCAL = {"bark", "yip", "whine", "howl", "growl", "pant", "yawn"}

# altezza della voce per razza (Hz): il maremmano ha un vocione, lo shiba strilla
PITCH = dict(maremmano=230, golden=310, collie=400, dachshund=470, shiba=520, meticcio=450, pippi=600, gina=520)
# il gatto: i versi da cane diventano miagolii, fusa, trilli e soffi
CAT_SOUND = dict(bark="meow", yip="trill", whine="meow", howl="meow", growl="hiss", pant="purr", snore="purr")
# la capra bela, sbuffa e non ansima (pant: nessun suono)
GOAT_SOUND = dict(bark="bleat", yip="bleat", whine="bleat", howl="bleat", growl="snort", pant="", yawn="bleat")


# ------------------------------------------------------------------ mattoncini di sintesi
def bandpass(xs, f0, q):
    """Filtro passa-banda (biquad RBJ)."""
    w = 2 * math.pi * f0 / RATE
    alpha = math.sin(w) / (2 * q)
    b0, b2 = alpha, -alpha
    a0, a1, a2 = 1 + alpha, -2 * math.cos(w), 1 - alpha
    b0, b2, a1, a2 = b0 / a0, b2 / a0, a1 / a0, a2 / a0
    out, x1, x2, y1, y2 = [], 0.0, 0.0, 0.0, 0.0
    for x in xs:
        y = b0 * x + b2 * x2 - a1 * y1 - a2 * y2
        out.append(y)
        x2, x1, y2, y1 = x1, x, y1, y
    return out


def lowpass(xs, k):
    out, y = [], 0.0
    for x in xs:
        y += k * (x - y)
        out.append(y)
    return out


def mix(*parts):
    n = max(len(p) for _, p in parts)
    out = [0.0] * n
    for gain, p in parts:
        for i, v in enumerate(p):
            out[i] += gain * v
    return out


def place(dst, src, at):
    i0 = int(at * RATE)
    if len(dst) < i0 + len(src):
        dst.extend([0.0] * (i0 + len(src) - len(dst)))
    for i, v in enumerate(src):
        dst[i0 + i] += v
    return dst


def voice(dur, freq, harmonics=8, breath=0.3, rng=None):
    """Sorgente vocale: armoniche della frequenza (funzione del tempo) più un po' di soffio."""
    rng = rng or random.Random(1)
    out, ph = [], 0.0
    for i in range(int(dur * RATE)):
        t = i / RATE
        ph += 2 * math.pi * freq(t) / RATE
        s = sum(math.sin(k * ph) / k ** 0.9 for k in range(1, harmonics + 1))
        out.append(s * 0.5 + breath * (rng.random() * 2 - 1))
    return out


def formants(src, fs, scale=1.0):
    return mix(*[(g, bandpass(src, f * scale, q)) for f, q, g in fs])


def envelope(xs, attack, decay=None, release=0.03):
    n = len(xs)
    out = []
    for i, x in enumerate(xs):
        t = i / RATE
        a = min(1.0, t / attack) if attack > 0 else 1.0
        d = math.exp(-t / decay) if decay else 1.0
        r = min(1.0, (n - i) / (release * RATE))
        out.append(x * a * d * r)
    return out


def noise(dur, rng):
    return [rng.random() * 2 - 1 for _ in range(int(dur * RATE))]


def bursts(count, every, length, band, q, rng, jitter=0.3):
    out = []
    for k in range(count):
        b = envelope(bandpass(noise(length, rng), band * rng.uniform(0.85, 1.15), q), 0.004, length / 3)
        place(out, b, k * every * rng.uniform(1 - jitter, 1 + jitter))
    return out


# ------------------------------------------------------------------ i suoni
def make(name, p):
    """Ritorna i campioni del suono `name` per una voce di altezza p (Hz)."""
    rng = random.Random(hash((name, p)) & 0xFFFF)
    fscale = (p / 330) ** 0.5  # cani piccoli: formanti più alte
    vow_a = [(700, 4, 1.0), (1250, 5, 0.6), (2600, 6, 0.25)]
    vow_u = [(380, 4, 1.0), (800, 5, 0.45), (2300, 7, 0.12)]

    def bark(pitch, dur=0.17):
        src = voice(dur, lambda t: pitch * (1.3 - 0.5 * t / dur), breath=0.45, rng=rng)
        return envelope(formants(src, vow_a, fscale), 0.006, 0.07)

    if name == "bark":
        out = place([], bark(p), 0.0)
        place(out, bark(p * 0.94), 0.26)
        if rng.random() < 0.6:
            place(out, bark(p * 0.9, 0.2), 0.52)
        return out
    if name == "yip":
        return place([], bark(p * 1.7, 0.1), 0.0)
    if name == "whine":
        src = voice(0.9, lambda t: p * 3.3 + 120 * math.sin(2 * math.pi * 1.6 * t) + 160 * t, 5, 0.08, rng)
        return envelope(formants(src, [(1800, 3, 1.0), (3200, 4, 0.4)], fscale), 0.08, None, 0.2)
    if name == "howl":
        src = voice(2.0, lambda t: p * (1.6 + 0.9 * min(t / 0.4, 1.0) - 0.25 * max(t - 1.3, 0)) * (1 + 0.025 * math.sin(2 * math.pi * 5.5 * t)), 7, 0.1, rng)
        return envelope(formants(src, vow_u, fscale), 0.25, None, 0.5)
    if name == "growl":
        src = voice(1.0, lambda t: p * 0.42 * (1 + 0.08 * math.sin(2 * math.pi * 23 * t)), 10, 0.6, rng)
        mod = [0.6 + 0.4 * math.sin(2 * math.pi * 26 * i / RATE + rng.random() * 0.4) for i in range(len(src))]
        return envelope(lowpass([a * b for a, b in zip(src, mod)], 0.12), 0.1, None, 0.25)
    if name == "pant":
        out = []
        for k in range(6):
            breath = bandpass(noise(0.13, rng), 1400 * fscale, 0.9)
            place(out, envelope(breath, 0.03, 0.05), k * 0.28)
            place(out, envelope([0.5 * v for v in bandpass(noise(0.1, rng), 1100 * fscale, 0.9)], 0.03, 0.04), k * 0.28 + 0.14)
        return out
    if name == "yawn":
        src = voice(1.3, lambda t: p * (1.0 + 0.6 * math.sin(math.pi * min(t / 1.1, 1.0))), 6, 0.35, rng)
        out = envelope(formants(src, vow_a, fscale), 0.2, None, 0.35)
        return place(out, envelope(bandpass(noise(0.03, rng), 1500, 2), 0.001, 0.008), 1.28)  # schiocco della mascella
    if name == "sniff":
        return bursts(4, 0.11, 0.07, 3200, 1.5, rng, 0.15)
    if name == "lick":
        return bursts(3, 0.16, 0.035, 2200, 3, rng)
    if name == "shake":
        n = noise(1.1, rng)
        flap = [v * (0.5 + 0.5 * math.sin(2 * math.pi * 11 * i / RATE)) ** 2 for i, v in enumerate(n)]
        return envelope(bandpass(flap, 900, 0.8), 0.05, 0.6)
    if name == "scratch":
        return bursts(16, 0.07, 0.04, 2600, 1.2, rng, 0.1)
    if name == "dig":
        return mix((1.0, bursts(10, 0.12, 0.07, 700, 1.0, rng)), (0.6, bursts(14, 0.09, 0.02, 3000, 2, rng)))
    if name == "crunch":
        out = []
        for k in range(5):
            crack = [(rng.random() * 2 - 1) if rng.random() < 0.25 else 0.0 for _ in range(int(0.11 * RATE))]
            place(out, envelope(bandpass(crack, 2800, 1.0), 0.003, 0.05), k * 0.24 + rng.uniform(0, 0.05))
        return out
    if name == "snore":
        n = noise(1.6, rng)
        flutter = [v * (0.6 + 0.4 * math.sin(2 * math.pi * 28 * i / RATE)) * math.sin(math.pi * i / len(n)) for i, v in enumerate(n)]
        return [0.6 * v for v in bandpass(flutter, 260, 1.2)]
    if name == "bounce":
        src = [math.sin(2 * math.pi * (170 - 300 * i / RATE) * i / RATE) for i in range(int(0.12 * RATE))]
        return envelope(mix((1.0, src), (0.3, bandpass(noise(0.12, rng), 1800, 2))), 0.002, 0.03)
    if name == "clack":
        src = [math.sin(2 * math.pi * 900 * i / RATE) + 0.7 * math.sin(2 * math.pi * 1350 * i / RATE) for i in range(int(0.09 * RATE))]
        return envelope(mix((0.6, src), (0.5, bandpass(noise(0.09, rng), 2500, 3))), 0.001, 0.02)
    if name == "thud":
        src = [math.sin(2 * math.pi * 85 * i / RATE) for i in range(int(0.14 * RATE))]
        return envelope(mix((1.0, src), (0.4, lowpass(noise(0.14, rng), 0.08))), 0.002, 0.04)
    if name == "chirp":  # cinguettio degli uccellini: fischi brevi che salgono
        out = []
        for k in range(rng.randint(3, 5)):
            f0, dur = rng.uniform(3200, 4200), rng.uniform(0.05, 0.09)
            n = int(dur * RATE)
            tw = [math.sin(2 * math.pi * (f0 + 2500 * i / n) * i / RATE) for i in range(n)]
            place(out, envelope(tw, 0.005, 0.03), k * 0.12)
        return out
    if name == "meow":  # "mi-a-u": l'altezza sale e scende, la vocale passa da i ad a ad u
        dur = rng.uniform(0.55, 0.8)
        src = voice(dur, lambda t: p * (0.95 + 0.45 * math.sin(math.pi * min(t / (dur * 0.75), 1.0)) - 0.2 * t / dur), 7, 0.08, rng)
        vows = [formants(src, f, fscale) for f in ([(320, 4, 1.0), (2400, 6, 0.5)], vow_a, vow_u)]
        out = []
        for i in range(len(src)):
            x = i / len(src)
            wi, wu = max(0.0, 1 - x / 0.3), max(0.0, (x - 0.55) / 0.45)
            out.append(wi * vows[0][i] + max(0.0, 1 - wi - wu) * vows[1][i] + wu * vows[2][i])
        return envelope(out, 0.04, None, 0.15)
    if name == "trill":  # "mrrp": breve, arrotolato, all'insù
        src = voice(0.3, lambda t: p * (0.85 + 0.6 * t / 0.3), 6, 0.1, rng)
        roll = [v * (0.55 + 0.45 * math.sin(2 * math.pi * 32 * i / RATE)) for i, v in enumerate(formants(src, vow_u, fscale))]
        return envelope(roll, 0.02, None, 0.08)
    if name == "purr":  # fusa: impulsi gravi ~26 al secondo, più forti espirando che inspirando
        out, at = [], 0.0
        for dur, gain in ((0.8, 1.0), (0.7, 0.6), (0.8, 1.0), (0.7, 0.6)):
            n = noise(dur, rng)
            pulse = [v * (0.5 + 0.5 * math.sin(2 * math.pi * 26 * i / RATE)) ** 6 * math.sin(math.pi * i / len(n)) * gain
                     for i, v in enumerate(n)]
            place(out, lowpass(bandpass(pulse, 160, 0.6), 0.2), at)
            at += dur
        return out
    if name == "chatter":  # il gatto che guarda gli uccellini e batte i denti
        out = bursts(7, 0.075, 0.025, 2400, 2.5, rng, 0.1)
        return mix((1.0, out), (0.5, place([], envelope(formants(voice(0.5, lambda t: p * 1.3, 5, 0.2, rng), vow_a, fscale), 0.01, 0.2), 0.0)))
    if name == "whirr":  # molla del topolino a carica: ingranaggi che ronzano
        n = int(0.9 * RATE)
        tick = [(1.0 if (i * 38 // RATE) % 2 == 0 else -1.0) * (0.6 + 0.4 * math.sin(2 * math.pi * 3 * i / RATE)) for i in range(n)]
        return envelope(mix((0.5, bandpass(tick, 900, 2)), (0.5, bandpass(noise(0.9, rng), 3500, 3))), 0.02, None, 0.2)
    if name == "bleat":  # "mèèèh": nasale, tremolante, prima chiusa (m) poi aperta (è) e calante
        dur = rng.uniform(0.75, 1.0)
        src = voice(dur, lambda t: p * (1.05 - 0.15 * t / dur) * (1 + 0.07 * math.sin(2 * math.pi * 7.5 * t)), 9, 0.12, rng)
        vow_e = [(550, 4, 1.0), (1900, 6, 0.7), (2700, 7, 0.3), (250, 3, 0.4)]  # è con un po' di naso
        out = formants(src, vow_e, fscale)
        out = [v * (0.65 + 0.35 * math.sin(2 * math.pi * 22 * i / RATE)) * (0.35 if i < 0.07 * RATE else 1.0)
               for i, v in enumerate(out)]  # il tremolio della voce di capra
        return envelope(out, 0.05, None, 0.25)
    if name == "snort":  # sbuffo dal naso prima della testata
        return envelope(bandpass(noise(0.3, rng), 900, 0.8), 0.01, 0.12)
    if name == "plop":  # palline che cadono e rimbalzano
        out = []
        for k in range(rng.randint(5, 8)):
            f = rng.uniform(300, 480)
            tick = [math.sin(2 * math.pi * f * i / RATE) for i in range(int(0.05 * RATE))]
            place(out, envelope(tick, 0.002, 0.012), k * 0.13 + rng.uniform(0, 0.04))
        return out
    if name == "chew":  # ruminare: masticate morbide e regolari
        return bursts(4, 0.45, 0.12, 500, 1.2, rng, 0.1)
    if name == "hiss":  # il gatto soffia
        return envelope(bandpass(noise(0.7, rng), 4500, 0.7), 0.04, None, 0.25)
    if name == "jingle":  # sonagli della slitta: colpetti metallici fitti e inarmonici
        out = []
        for k in range(14):
            f0 = rng.uniform(2600, 3400)
            n = int(0.18 * RATE)
            ring = [math.exp(-i / (0.04 * RATE)) * (math.sin(2 * math.pi * f0 * i / RATE)
                                                     + 0.6 * math.sin(2 * math.pi * f0 * 2.76 * i / RATE)) for i in range(n)]
            place(out, ring, k * 0.075 + rng.uniform(0, 0.02))
        return envelope(out, 0.005, None, 0.2)
    raise KeyError(name)


NAMES = ["bark", "yip", "whine", "howl", "growl", "pant", "yawn", "sniff", "lick", "shake", "scratch", "dig",
         "crunch", "snore", "bounce", "clack", "thud", "chirp", "hiss", "jingle", "meow", "trill", "purr", "chatter", "whirr",
         "bleat", "snort", "plop", "chew"]
VOLUME = dict(plop=0.5, chew=0.5, snort=0.7, purr=0.8, chatter=0.6, whirr=0.4, snore=0.5, sniff=0.7, lick=0.6, pant=0.7, bounce=0.8, clack=0.8, thud=0.9, chirp=0.5, hiss=0.7, jingle=0.5)


def read_wav(path):
    """WAV mono 16 bit → campioni float."""
    with wave.open(str(path)) as w:
        if w.getsampwidth() != 2 or w.getnchannels() != 1:
            raise ValueError("serve un WAV mono a 16 bit")
        rate, raw = w.getframerate(), w.readframes(w.getnframes())
    xs = [v / 32768 for (v,) in struct.iter_unpack("<h", raw)]
    return resample(xs, rate / RATE) if rate != RATE else xs


def resample(xs, factor):
    """Ricampiona: factor > 1 accorcia e alza l'intonazione (come una voce più piccola)."""
    n = int(len(xs) / factor)
    out = []
    for i in range(n):
        x = i * factor
        j = int(x)
        a = x - j
        out.append(xs[j] * (1 - a) + (xs[j + 1] if j + 1 < len(xs) else 0.0) * a)
    return out


def recorded(name, breed):
    """Campioni della registrazione vera per quel suono e quella razza, oppure None."""
    stem = SOURCE.get(name, {}).get(breed, name)
    path = RECORDED / f"{stem}.wav"
    if not path.exists():
        return None
    xs = read_wav(path)
    return resample(xs, SHIFT.get(breed, 1.0)) if name in VOCAL else xs


def write_wav(path, samples, volume=0.55):
    peak = max((abs(s) for s in samples), default=1.0) or 1.0
    k = volume / peak
    data = b"".join(struct.pack("<h", int(max(-1.0, min(1.0, s * k)) * 32767)) for s in samples)
    tmp = path.with_suffix(".part")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(data)
    tmp.replace(path)


class Player:
    """Suona i versi in background. I file si generano la prima volta e restano in cache."""

    def __init__(self, cache_dir, breed, enabled=True):
        self.dir = Path(cache_dir) / f"v{VERSION}"
        self.enabled = enabled
        self.breed = None
        self.procs = []
        self.ready = set()
        self.cmd = self.backend()
        self.set_breed(breed)

    @staticmethod
    def backend():
        if sys.platform == "win32":
            return "winsound"
        if sys.platform == "darwin":
            return ["afplay"]
        # nel Flatpak pw-play c'è ma non raggiunge PipeWire: lì passa solo l'audio di PulseAudio
        for exe in ("paplay",) if os.environ.get("FLATPAK_ID") else ("pw-play", "paplay", "aplay"):
            if shutil.which(exe):
                return [exe]
        return None

    def set_breed(self, breed):
        if breed == self.breed:
            return
        self.breed = breed
        threading.Thread(target=self.prepare, args=(breed,), daemon=True).start()

    def path(self, name, breed):
        return self.dir / f"{name}_{breed}.wav"

    def prepare(self, breed):
        """Genera (una volta sola) tutti i suoni della razza: ~1 s di calcolo in un thread."""
        self.dir.mkdir(parents=True, exist_ok=True)
        p = PITCH.get(breed, 330)
        for name in NAMES:
            path = self.path(name, breed)
            if not path.exists():
                try:
                    xs = recorded(name, breed)
                    write_wav(path, make(name, p) if xs is None else xs, 0.55 * VOLUME.get(name, 1.0))
                except (OSError, ValueError):
                    return
            self.ready.add((name, breed))

    def play(self, name):
        b = dog3d.BREEDS.get(self.breed, {})
        if b.get("cat"):
            name = CAT_SOUND.get(name, name)
        elif b.get("goat"):
            name = GOAT_SOUND.get(name, name)
        if not self.enabled or self.cmd is None or (name, self.breed) not in self.ready:
            return
        path = str(self.path(name, self.breed))
        if self.cmd == "winsound":
            import winsound
            winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            return
        self.procs = [p for p in self.procs if p.poll() is None]
        if len(self.procs) >= 3:  # non accavallare troppi versi
            return
        try:
            self.procs.append(subprocess.Popen(self.cmd + [path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        except OSError:
            self.cmd = None
