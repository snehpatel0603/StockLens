"""Rebuild from two pinned CSVs using python -m scripts.train_sentiment <directory>."""

import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

from sklearn.feature_extraction.text import CountVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import classification_report

from stocklens.sentiment import LABELS, WEIGHTS, classify, features

DIGESTS = {
    "train": "71aa99d0d37feced03c999ec23b5b25302c92f39d69b6acb0a37aa076c5420e8",
    "valid": "31ea8274c98b52212daa68f2fb962811bf1913c1efe51b99765c8e2311806de6",
}


def read(folder, split):
    path = folder / f"sent_{split}.csv"
    if hashlib.sha256(path.read_bytes()).hexdigest() != DIGESTS[split]:
        raise ValueError("Unexpected dataset revision")
    seen = set()
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            key = frozenset(features(row["text"]))
            if key and key not in seen:
                seen.add(key)
                yield row["text"], int(row["label"])


def train(folder):
    texts, labels = zip(*read(folder, "train"), strict=True)
    vectorizer = CountVectorizer(analyzer=features, min_df=5, binary=True)
    x = vectorizer.fit_transform(texts)
    fit = LogisticRegression(C=2, max_iter=500, tol=1e-6).fit(x, labels)
    terms = dict(
        zip(
            vectorizer.get_feature_names_out(),
            fit.coef_.T.round(6).tolist(),
            strict=True,
        )
    )
    WEIGHTS.write_text(
        json.dumps(
            {"bias": fit.intercept_.round(6).tolist(), "terms": terms},
            sort_keys=True,
            separators=(",", ":"),
        )
        + "\n"
    )
    seen = {frozenset(features(t)) for t in texts}
    valid = [
        (t, LABELS[y])
        for t, y in read(folder, "valid")
        if frozenset(features(t)) not in seen
    ]
    actual = [y for _, y in valid]
    predicted = [classify(t) for t, _ in valid]
    print(len(texts), len(valid), Counter(predicted))
    print(classification_report(actual, predicted, zero_division=0, digits=3))


if __name__ == "__main__":
    train(Path(sys.argv[1]))
