"""Length-normalized BM25 keyword retrieval over the markdown files in knowledge/.

Each "## Heading" section becomes one passage that keeps its file and source label.
Uses only Python's standard library, so it stays easy to explain and deploy.
"""

import math
import re
import unicodedata
from collections import Counter
from pathlib import Path

KNOWLEDGE_DIR = Path(__file__).resolve().parent.parent / "knowledge"
MIN_SCORE = 2.0
BM25_K1 = 1.2
BM25_B = 0.5

IMPORTANT_NUMBERS = {"911", "9003", "13"}

STOPWORDS = {
    # English function words and common filler verbs/adjectives
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being", "am",
    "to", "of", "in", "on", "at", "by", "as", "and", "or", "but", "if", "so",
    "it", "its", "this", "that", "these", "those", "he", "she", "they", "them",
    "their", "there", "here", "we", "our", "us", "you", "your", "i", "me", "my",
    "do", "does", "did", "done", "dont", "cant", "wont", "im", "ive", "youre",
    "have", "has", "had", "will", "would", "can", "could", "should", "may", "might",
    "why", "what", "how", "when", "where", "who", "which",
    "for", "with", "from", "into", "over", "under", "about", "after", "before",
    "up", "out", "off", "down", "no", "not", "yes", "all", "any", "some", "one", "two",
    "many", "much", "more", "most", "also", "too", "just", "very", "than", "then",
    "tell", "please", "play", "game", "games", "make", "makes", "made",
    "get", "gets", "got", "go", "goes", "going", "give", "gives", "use", "uses", "used",
    "keep", "keeps", "know", "knows", "want", "wants", "need", "needs", "like", "likes",
    "good", "great", "bad", "big", "small", "thing", "things", "way", "ways",
    "lot", "lots", "help", "helps", "helping", "say", "says",
    # Common Tagalog function words / fillers
    "ang", "ng", "sa", "na", "ay", "mga", "po", "ko", "mo", "ako", "ikaw",
    "kami", "tayo", "siya", "ito", "iyan", "iyon", "ba", "pa", "lang",
    "din", "rin", "kasi", "pero", "kung", "ano", "bakit", "paano", "saan",
    "kailan", "sino", "pwede", "gusto", "meron", "yung", "ung", "naman", "talaga",
}

# Bidirectional concept groups: every word in a group maps to the canonical token.
# Keeping one canonical token per concept avoids double-counting synonyms.
CONCEPT_GROUPS = {
    "typhoon": ("typhoon", "typhoons", "bagyo", "cyclone", "cyclones", "storm", "storms"),
    "flood": ("flood", "floods", "flooding", "flooded", "floodwater", "baha", "bumabaha"),
    "heat": ("heat", "hot", "hotter", "init", "mainit", "heatwave"),
    "warm": ("warm", "warmer", "warming"),
    "rain": ("rain", "rains", "rainy", "rainfall", "ulan", "uulan", "maulan", "tagulan"),
    "drought": ("drought", "droughts", "dry", "tagtuyot"),
    "trash": ("trash", "waste", "garbage", "basura", "kalat", "rubbish"),
    "recycle": ("recycle", "recycles", "recycled", "recycling", "recyclable"),
    "reuse": ("reuse", "reuses", "reused", "reusing", "reusable"),
    "reduce": ("reduce", "reduces", "reduced", "reducing"),
    "3r": ("3r", "3rs"),
    "tree": ("tree", "trees", "puno", "forest", "forests", "gubat"),
    "sea": ("sea", "seas", "ocean", "oceans", "dagat", "karagatan", "coast", "coastal", "shore"),
    "pawikan": ("pawikan", "turtle", "turtles", "pagong"),
    "coral": ("coral", "corals", "reef", "reefs", "bahura"),
    "bleach": ("bleach", "bleaching", "bleached"),
    "mangrove": ("mangrove", "mangroves", "bakawan"),
    "plastic": ("plastic", "plastics", "plastik"),
    "electricity": ("electricity", "electric", "kuryente", "power", "energy"),
    "solar": ("solar", "sun", "sunny", "sunlight"),
    "water": ("water", "tubig"),
    "wind": ("wind", "winds", "windy", "hangin"),
    "worry": ("worry", "worried", "worries", "anxious", "scared", "afraid", "fear", "takot", "sad", "malungkot", "feeling", "feelings"),
    "ice": ("ice", "glacier", "glaciers", "melt", "melting"),
    "volcano": ("volcano", "volcanoes", "geothermal"),
    "pagasa": ("pagasa",),
    "clean": ("clean", "renewable"),
    "plant": ("plant", "plants", "planting", "seed", "seeds", "garden"),
    "canal": ("canal", "canals", "drain", "drains"),
    "safe": ("safe", "safety", "ligtas", "ready", "prepare", "prepared"),
    "gobag": ("gobag", "evacuate", "evacuation", "emergency"),
    "weather": ("weather", "panahon"),
    "climate": ("climate", "klima"),
}

CANONICAL = {
    word: canonical
    for canonical, words in CONCEPT_GROUPS.items()
    for word in words
}


def _fold_ascii(text):
    normalized = unicodedata.normalize("NFKD", text.lower())
    return normalized.encode("ascii", "ignore").decode("ascii")


def _stem(word):
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith("ing") and len(word) > 5:
        base = word[:-3]
        return base if base not in STOPWORDS else word
    if word.endswith("es") and len(word) > 4 and word.endswith(("ches", "shes", "sses", "xes")):
        return word[:-2]
    if word.endswith("s") and len(word) > 3 and not word.endswith("ss"):
        return word[:-1]
    return word


def _tokens(text):
    folded = _fold_ascii(text)
    folded = re.sub(r"['’]s\b", "", folded)
    folded = re.sub(r"\bgo[\s-]+bag\b", "gobag", folded)
    folded = re.sub(r"\btag[\s-]+ulan\b", "tagulan", folded)
    folded = re.sub(r"\b3\s*r'?s?\b", "3r", folded)

    out = []
    for raw in re.findall(r"[a-z0-9]+", folded):
        if raw.isdigit():
            if raw in IMPORTANT_NUMBERS:
                out.append(raw)
            continue
        if raw in STOPWORDS or len(raw) < 2:
            continue
        token = CANONICAL.get(raw)
        if token is None:
            stemmed = _stem(raw)
            token = CANONICAL.get(stemmed, stemmed)
        if token in STOPWORDS or len(token) < 2:
            continue
        out.append(token)
    return out


def _load():
    passages = []
    for path in sorted(KNOWLEDGE_DIR.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines()
        source = path.stem.replace("_", " ")
        if lines and lines[0].lower().startswith("source:"):
            source = lines[0].split(":", 1)[1].strip()
        for block in re.split(r"^## ", text, flags=re.MULTILINE)[1:]:
            title, _, body = block.partition("\n")
            body = body.strip()
            if not title.strip() or not body:
                continue
            token_counts = Counter(_tokens(f"{title} {title} {body}"))
            passages.append({
                "file": path.name,
                "title": title.strip(),
                "text": body,
                "source": source,
                "tokens": token_counts,
                "length": sum(token_counts.values()),
            })
    return passages


PASSAGES = _load()
_NUM_PASSAGES = len(PASSAGES)
_AVG_LEN = (sum(p["length"] for p in PASSAGES) / _NUM_PASSAGES) if _NUM_PASSAGES else 1.0
_DOC_FREQ = Counter(token for p in PASSAGES for token in p["tokens"])


def search(query, limit=3):
    """Return up to `limit` relevant passages, or [] when nothing matches well."""
    query_tokens = set(_tokens(query))
    if not query_tokens or not PASSAGES:
        return []
    scored = []
    for passage in PASSAGES:
        score = 0.0
        dl = passage["length"] or 1
        norm = BM25_K1 * (1 - BM25_B + BM25_B * (dl / _AVG_LEN))
        for token in query_tokens:
            tf = passage["tokens"].get(token, 0)
            if tf:
                df = _DOC_FREQ[token]
                idf = math.log(1 + (_NUM_PASSAGES - df + 0.5) / (df + 0.5))
                score += idf * ((tf * (BM25_K1 + 1)) / (tf + norm))
        if score >= MIN_SCORE:
            scored.append((score, passage))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [
        {"title": p["title"], "text": p["text"][:900], "source": f'{p["file"]} ({p["source"]})'}
        for _, p in scored[:limit]
    ]