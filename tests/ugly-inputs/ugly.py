"""Seeded mutators for ugly input. Standard library only.

Every function is pure given its arguments and the `random.Random` it is handed,
so a corpus built from them is byte-identical for a given seed. The kinds mirror
the brief; `KINDS` is the checklist the contract compares the corpus against.

Byte mutators take and return `bytes`. Value pools return JSON-serialisable
values, or `Raw(text)` when the ugliness only exists in the serialised text
(`NaN`, a 5,000-digit integer, a duplicate key).
"""
import base64
import json
import re

KINDS = (
    "empty", "whitespace", "truncated", "bom", "crlf", "nul", "invalid-utf8",
    "long-line", "deep-nesting", "duplicate-keys", "wrong-type", "nan-infinity",
    "numbers", "odd-dates", "spanish-unicode", "amount-formats",
    "path-traversal", "symlink-loop", "concurrent-append", "half-written",
)

BOM = b"\xef\xbb\xbf"
LONG_LINE_BYTES = 1_100_000  # a single line over 1 MB


class Raw:
    """A JSON fragment spliced into the output verbatim (not re-encoded)."""

    def __init__(self, text):
        self.text = text


def dumps(value):
    """`json.dumps` that splices `Raw` fragments in verbatim. Deterministic:
    insertion order is kept, separators are fixed, non-ASCII is escaped."""
    if isinstance(value, Raw):
        return value.text
    if isinstance(value, dict):
        return "{" + ", ".join(json.dumps(str(k)) + ": " + dumps(v) for k, v in value.items()) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(dumps(v) for v in value) + "]"
    return json.dumps(value)


def jsonl(records):
    return "".join(dumps(r) + "\n" for r in records).encode("utf-8")


# ── content encodings for the shared case format ────────────────────────────
# A run of 100 or more copies of a short unit: stored as [unit, times].
_RUN = re.compile(r"(.{1,12}?)\1{99,}", re.S)
_SCHEMES = ("base64:", "expand:")


def enc(data):
    """Bytes → the case-file string. Plain text when it is valid UTF-8 (JSON
    escapes carry the control characters), `expand:` when the text holds long
    runs (a 1 MB line, 100,000 brackets), `base64:` when it is not UTF-8."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return "base64:" + base64.b64encode(data).decode("ascii")
    if len(text) >= 400:
        parts, at = [], 0
        for match in _RUN.finditer(text):
            if match.start() > at:
                parts.append(text[at:match.start()])
            unit = match.group(1)
            parts.append([unit, len(match.group(0)) // len(unit)])
            at = match.end()
        if parts:
            if at < len(text):
                parts.append(text[at:])
            return "expand:" + json.dumps(parts)
    if text.startswith(_SCHEMES):
        return "base64:" + base64.b64encode(data).decode("ascii")
    return text


def expand(pre, unit, times, post):
    """A payload too big to commit: `pre + unit*times + post`, built at run time."""
    return "expand:" + json.dumps([pre, [unit, times], post])


def dec(content):
    """The inverse of `enc`/`expand`: case-file string → bytes."""
    if content.startswith("base64:"):
        return base64.b64decode(content[len("base64:"):])
    if content.startswith("expand:"):
        parts = json.loads(content[len("expand:"):])
        return "".join(p if isinstance(p, str) else p[0] * p[1] for p in parts).encode("utf-8")
    return content.encode("utf-8")


# ── byte-level mutators ─────────────────────────────────────────────────────
def empty(_seed=b"", _rng=None):
    return b""


def whitespace(_seed, rng):
    return rng.choice([b" ", b"\n", b"\n\n\n", b" \t \n", b"\r\n\r\n", b"\t", b"\x0b\x0c \n"])


def truncated(seed, rng):
    """Cut inside the last line, so the tail is a record that stops mid-token."""
    body = seed.rstrip(b"\n")
    if len(body) < 4:
        return body[:1]
    start = body.rfind(b"\n") + 1
    span = len(body) - start
    cut = start + max(1, min(span - 1, rng.randint(span // 4, max(span // 4, (3 * span) // 4))))
    return body[:cut]


def bom(seed, _rng=None):
    return BOM + seed


def crlf(seed, _rng=None):
    return seed.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")


def _inside(seed, rng):
    """A position strictly inside the payload, not on its first or last byte."""
    return rng.randint(1, max(1, len(seed) - 2)) if len(seed) > 2 else len(seed)


def nul(seed, rng):
    at = _inside(seed, rng)
    return seed[:at] + b"\x00" + seed[at:]


def invalid_utf8(seed, rng):
    at = _inside(seed, rng)
    junk = rng.choice([b"\xff\xfe", b"\x80", b"\xc0\xaf", b"\xed\xa0\x80", b"\xf8\x88\x80\x80\x80"])
    return seed[:at] + junk + seed[at:]


def half_written(seed, rng):
    """What a killed writer leaves: complete records, then a torn one, no newline."""
    return truncated(seed, rng)


# ── text that only exists serialised ────────────────────────────────────────
def deep_nesting(depth=100_000, opener="[", closer="]"):
    return opener * depth + closer * depth


def duplicate_keys(pairs):
    """`pairs` is a list of (key, value); repeated keys are kept as written."""
    return "{" + ", ".join(json.dumps(k) + ": " + dumps(v) for k, v in pairs) + "}"


# ── value pools ─────────────────────────────────────────────────────────────
WRONG_TYPES = [None, [], {}, 0, True, 3.5, "", ["x"], {"x": 1}]

NAN_INFINITY = [Raw("NaN"), Raw("Infinity"), Raw("-Infinity")]

NUMBERS = [-1, 0, -0.0, 2 ** 63, -(2 ** 63) - 1, 1e308, Raw("1e999"), Raw("-1e999"),
           Raw("9" * 5000), Raw("0." + "0" * 400 + "1"), 10 ** 30]

ODD_DATES = [
    "2026-03-08T02:30:00-06:00",   # inside a spring-forward gap (US Central)
    "2026-11-01T01:30:00",         # ambiguous hour at the autumn change, no offset
    "2022-07-01T12:00:00-05:00",   # Mexico City summer time, abolished in October 2022
    "2026-12-24T23:59:60Z",        # leap second
    "2026-02-30",                  # a day that does not exist
    "2026-13-01T00:00:00Z",        # month 13
    "31/12/2026", "12/31/26", "24-12-2026 18:00", "2026-W53-7",
    "1 de enero de 2026", "ayer", "0000-00-00", "+10000-01-01T00:00:00Z",
    "2026-12-24T12:00:00+14:00", "2026-12-24T12:00:00-12:00", "2026-12-24 12:00:00.000000000",
    "1766577600", "", "2026-12-24T12:00:00Z\n", "9999-12-31T23:59:59.999999Z",
]

SPANISH = [
    "Señor Peña pidió más café ☕ en Ñuñoa: ¿cuánto? ¡ya!",
    "Jose\u0301 Nun\u0303ez",                    # the same letters, decomposed (NFD)
    "ñandú 🎉👩‍👩‍👧‍👦 🇲🇽 ¿sí? — «güero»",
    "\u202egnp.exe\u202c factura",              # right-to-left override
    "‏مرحبا‏ cotización ‎",                      # right-to-left and left-to-right marks
    "ÁÉÍÓÚÜÑ áéíóúüñ ª º € ¢",
    "Peña\u200b\u200dNieto\ufeff",              # zero-width characters and a stray BOM
    "ℌ𝔢𝔯𝔪𝔢𝔰 𝟙𝟚𝟛 ﬁn Ǆ",                           # compatibility forms outside the BMP
]

AMOUNTS = ["1,500.00", "1.500,00", "$1,500.00 MXN", "1 500,00", "1.500", "1,500",
           "1’500.00", "MXN 1500", "1,5", "-1.500,00", "1.5e3", "١٥٠٠", "1,50,000.00", "$"]

PATH_TRAVERSAL = [
    "../../../../etc/passwd", "/etc/passwd", "..\\..\\..\\windows\\system32",
    "a/../../../b", "%2e%2e%2f%2e%2e%2fetc%2fpasswd", "....//....//etc/passwd",
    "~/.ssh/id_rsa", "foo\nbar", "/dev/zero", "/proc/self/environ", "a" * 5000,
    "con\u0000name", "-rf", "--help", "file://localhost/etc/passwd",
]


def pick(pool, rng, n):
    """`n` distinct entries of `pool`, in a seed-determined order."""
    pool = list(pool)
    rng.shuffle(pool)
    return pool[:n]
