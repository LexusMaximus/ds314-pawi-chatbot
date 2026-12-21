"""Offline retrieval benchmark (0 Gemini API calls).

Run inside 'GenAI Exams/':
    python eval_retrieval.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from tools import retrieval  # noqa: E402

# (query, expected passage title; None means out of scope)
CASES = [
    ("What is climate change?", "What is climate change?"),
    ("Why is the greenhouse effect like a blanket?", "The greenhouse effect"),
    ("weather vs climate", "Weather vs climate"),
    ("Ano ang bagyo?", "Typhoons (bagyo)"),
    ("bakit nagkakaroon ng baha?", "Floods"),
    ("What do PAGASA wind signals mean?", "Wind signals"),
    ("How can I save water at home?", "Save water"),
    ("Paano makatipid ng kuryente?", "Save electricity"),
    ("What are the 3Rs?", "The 3Rs: reduce, reuse, recycle"),
    ("sorting trash RA 9003", "Sorting trash"),
    ("Why are coral reefs important?", "Coral reefs"),
    ("Ano ang bakawan?", "Mangroves"),
    ("Tell me about pawikan", "Pawikan (sea turtles)"),
    ("What should be in a go-bag?", "Go-bag basics"),
    ("I feel worried about climate change", "Feeling worried about climate change"),
    ("Bakit tumataas ang dagat?", "Why the sea is rising"),
    ("How do I make slime?", None),
    ("Who won the basketball game?", None),
    ("Solve my algebra equation", None),
]


def main():
    titles = {p["title"] for p in retrieval.PASSAGES}
    missing = [want for _, want in CASES if want and want not in titles]
    assert not missing, f"Expected titles not found in knowledge/*.md: {missing}"

    hit1 = hit3 = rejected = 0
    print("| Query | Expected | Top results | Status |")
    print("|---|---|---|---|")
    for query, want in CASES:
        got = [p["title"] for p in retrieval.search(query, limit=3)]
        if want is None:
            rejected += not got
            status = "rejected" if not got else "FALSE MATCH"
        else:
            hit1 += got[:1] == [want]
            hit3 += want in got
            status = "hit@1" if got[:1] == [want] else "hit@3" if want in got else "MISS"
        print(f"| {query} | {want or '(no match)'} | {', '.join(got) or '[]'} | {status} |")

    in_scope = sum(1 for _, want in CASES if want)
    out_scope = len(CASES) - in_scope
    print(f"\nhit@1: {hit1}/{in_scope} ({hit1 / in_scope:.0%})")
    print(f"hit@3: {hit3}/{in_scope} ({hit3 / in_scope:.0%})")
    print(f"Out-of-scope rejection: {rejected}/{out_scope} ({rejected / out_scope:.0%})")
    return 0 if hit3 == in_scope and rejected == out_scope else 1


if __name__ == "__main__":
    sys.exit(main())