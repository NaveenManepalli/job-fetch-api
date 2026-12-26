"""Small text helpers used by the registry and the search."""

import html
import re
import unicodedata

_COMPANY_NOISE = {"pvt", "private", "ltd", "limited", "inc", "llc", "llp", "corp", "corporation", "gmbh", "plc", "the", "co", "company"}


def plain(value: str) -> str:
    """Lower case, without accents, with single spaces between words."""
    ascii_like = "".join(c for c in unicodedata.normalize("NFKD", value) if not unicodedata.combining(c))
    return " ".join(re.findall(r"[^\W_]+", ascii_like.lower()))


def company_key(name: str) -> str:
    words = plain(name).split()
    return " ".join(w for w in words if w not in _COMPANY_NOISE) or " ".join(words)


def slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", plain(value)).strip("-")[:100] or "company"


_BLOCK_START = re.compile(r"<li\b[^>]*>", re.I)
_BLOCK_END = re.compile(r"<br\s*/?>|</(?:p|div|h[1-6]|ul|ol|li|section|tr)>", re.I)


def html_to_text(value: str | None) -> str:
    """Readable text with line breaks and list dashes. No tags are left."""
    text = re.sub(r"<(script|style|head)\b.*?</\1>", " ", value or "", flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", _BLOCK_END.sub("\n", _BLOCK_START.sub("\n- ", text)))
    text = re.sub(r"[ \t\u00a0]+", " ", html.unescape(text))
    return re.sub(r"\n{3,}", "\n\n", re.sub(r" *\n *", "\n", text)).strip()


def unique(*values: str | None) -> list[str]:
    """The texts that hold something, trimmed, each once, in order."""
    return list(dict.fromkeys(v.strip() for v in values if isinstance(v, str) and v.strip()))
