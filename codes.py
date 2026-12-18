# SPDX-License-Identifier: GPL-3.0-or-later
"""wordbird's encoders: text to binary and to Morse code (and back)."""

import math
import os
import re
import struct
import subprocess
import tempfile
import wave


# --- Binary -------------------------------------------------------------------

def to_binary(text, sep=" "):
    """Each UTF-8 byte as eight bits: "Hi" → "01001000 01101001"."""
    return sep.join(f"{b:08b}" for b in text.encode("utf-8"))


def looks_binary(text):
    return bool(re.fullmatch(r"\s*([01]{8}\s*)+", text))


def from_binary(text):
    bits = re.sub(r"\s+", "", text)
    if not re.fullmatch(r"[01]*", bits) or len(bits) % 8:
        raise ValueError("binary input must be groups of eight 0s and 1s")
    data = bytes(int(bits[i:i + 8], 2) for i in range(0, len(bits), 8))
    return data.decode("utf-8", "replace")


# --- Morse --------------------------------------------------------------------

# ITU-R M.1677-1, plus the common extensions for letters with diacritics.
MORSE = {
    "a": ".-", "b": "-...", "c": "-.-.", "d": "-..", "e": ".", "f": "..-.",
    "g": "--.", "h": "....", "i": "..", "j": ".---", "k": "-.-", "l": ".-..",
    "m": "--", "n": "-.", "o": "---", "p": ".--.", "q": "--.-", "r": ".-.",
    "s": "...", "t": "-", "u": "..-", "v": "...-", "w": ".--", "x": "-..-",
    "y": "-.--", "z": "--..",
    "0": "-----", "1": ".----", "2": "..---", "3": "...--", "4": "....-",
    "5": ".....", "6": "-....", "7": "--...", "8": "---..", "9": "----.",
    ".": ".-.-.-", ",": "--..--", "?": "..--..", "'": ".----.", "!": "-.-.--",
    "/": "-..-.", "(": "-.--.", ")": "-.--.-", "&": ".-...", ":": "---...",
    ";": "-.-.-.", "=": "-...-", "+": ".-.-.", "-": "-....-", "_": "..--.-",
    '"': ".-..-.", "$": "...-..-", "@": ".--.-.",
    "ä": ".-.-", "æ": ".-.-", "à": ".--.-", "å": ".--.-", "ç": "-.-..",
    "ð": "..--.", "é": "..-..", "è": ".-..-", "ĝ": "--.-.", "ĥ": "----",
    "ĵ": ".---.", "ñ": "--.--", "ö": "---.", "ø": "---.", "ŝ": "...-.",
    "þ": ".--..", "ü": "..--", "ŭ": "..--", "ß": "...--..",
}
FROM_MORSE = {}
for ch, code in MORSE.items():
    FROM_MORSE.setdefault(code, ch)

# Typographic variants that have no Morse code of their own.
FOLD = {"“": '"', "”": '"', "„": '"', "‘": "'", "’": "'", "–": "-", "—": "-"}


def to_morse(text):
    """Letters separated by spaces, words by " / ". Returns (code, skipped)."""
    words, skipped = [], []
    for word in text.split():
        letters = []
        for ch in word.lower():
            ch = FOLD.get(ch, ch)
            if ch in MORSE:
                letters.append(MORSE[ch])
            else:
                skipped.append(ch)
        if letters:
            words.append(" ".join(letters))
    return " / ".join(words), sorted(set(skipped))


def looks_morse(text):
    return bool(re.fullmatch(r"[.\-·−/|\s]+", text)) and any(c in text for c in ".·")


def from_morse(text):
    text = text.replace("·", ".").replace("−", "-").replace("|", "/")
    words = []
    for word in re.split(r"\s*/\s*|\s{3,}", text.strip()):
        words.append("".join(FROM_MORSE.get(code, "#") for code in word.split()))
    return " ".join(words)


def morse_wav(code, path, wpm=18, freq=650, rate=22050):
    """Write the code as a sine tone (PARIS timing: a dot is 1.2/wpm s)."""
    unit = 1.2 / wpm
    ramp = int(rate * 0.005)  # 5 ms fades, so the tones don't click
    frames = bytearray()

    def tone(units):
        n = int(rate * unit * units)
        for i in range(n):
            env = min(1.0, i / ramp, (n - i) / ramp)
            frames.extend(struct.pack("<h", int(12000 * env * math.sin(2 * math.pi * freq * i / rate))))

    def gap(units):
        frames.extend(b"\0\0" * int(rate * unit * units))

    for w, word in enumerate(code.split(" / ")):
        if w:
            gap(7)
        for l, letter in enumerate(word.split()):
            if l:
                gap(3)
            for s, sym in enumerate(letter):
                if s:
                    gap(1)
                tone(1 if sym == "." else 3)
    gap(2)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))


def play_morse(code, player, wpm=18, save=None):
    """Play the code; with save, keep the WAV at that path instead."""
    if save:
        morse_wav(code, save, wpm)
        return save
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "morse.wav")
        morse_wav(code, path, wpm)
        if subprocess.run(player + [path]).returncode != 0:
            raise RuntimeError(f"{player[0]} could not play the recording")
    return None
