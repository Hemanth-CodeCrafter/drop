import re
import unicodedata

_WS = re.compile(r"\s+")


def normalize_name(name: str) -> str:
    """Canonical key for a free-text material name: NFKC, trimmed, single-spaced, casefolded."""
    return _WS.sub(" ", unicodedata.normalize("NFKC", name)).strip().casefold()


def join_names(names: list[str]) -> str:
    """'A' / 'A and B' / 'A, B and C'."""
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + " and " + names[-1]
