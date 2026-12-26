import re

# Addresses that are published for something other than applying or a general question.
NOT_FOR_JOBS = re.compile(r"support|help|privacy|legal|security|press|media|sales|billing|abuse|dpo|gdpr|accom|accessib|fraud|scam|investor|no-?reply|example|name|you", re.I)

_HARDWARE = re.compile(r"\b(hardware|robot\w*|drones?|satellites?|rockets?|semiconductors?|microchips?|aircraft|airplanes?|batter(?:y|ies)|wearables?|smartwatch\w*|sensors?|electronics?|"
                       r"nuclear|reactors?|3d print\w*|aerospace|electric vehicles?|medical devices?|spacecraft|manufactur\w*)\b", re.I)
_SOFTWARE = re.compile(r"\b(software|saas|apps?|applications?|web\w*|online|internet|cloud|platforms?|api|artificial intelligence|machine learning|fintech|digital|e-?commerce|search engine|"
                       r"social (?:network\w*|media|news)|video games?|mobile|databases?|developer tools?|\w*sites?|open source)\b", re.I)


def infer_field(*texts: str | None) -> str:
    """Software, hardware or both, from the words used to describe a company. No clear words: unknown."""
    text = " ".join(t for t in texts if t)
    hard, soft = bool(_HARDWARE.search(text)), bool(_SOFTWARE.search(text))
    return "both" if hard and soft else "hardware" if hard else "software" if soft else "unknown"
