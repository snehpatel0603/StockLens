"""Small financial text classifier. Only numeric weights are loaded at runtime."""

import json
import math
import re
from functools import lru_cache
from itertools import pairwise
from pathlib import Path

WEIGHTS = Path(__file__).with_name("sentiment.json")
LABELS = ("Bearish", "Bullish", "Neutral")


def features(text):
    clean = re.sub(r"https?://\S+|[$@]\w+", " ", text.lower())
    words = re.findall(r"[a-z]+", clean)
    return set(words) | {a + " " + b for a, b in pairwise(words)}


@lru_cache(maxsize=1)
def model():
    return json.loads(WEIGHTS.read_text())


def classify(headline):
    weights = model()
    scores = weights["bias"].copy()
    for term in sorted(features(headline)):
        if term in weights["terms"]:
            for i, w in enumerate(weights["terms"][term]):
                scores[i] += w
    best = max(scores)
    strength = 1 / sum(math.exp(x - best) for x in scores)
    if strength < 0.75:
        return "Mixed"
    return LABELS[scores.index(best)]
