"""Rebuild the illustrative delivery-risk model. Python stdlib only."""
import argparse
import json
import math
import random
from pathlib import Path

FEATURES = ["previous", "address", "availability", "cash", "refusal", "silent", "aged"]


def scenarios(size, seed):
    """Independent simulated failure channels, not observed logistics outcomes."""
    rng = random.Random(seed)
    for _ in range(size):
        previous = rng.random() < 0.65
        reason = rng.choice(["address", "availability", "cash", "refusal", "other"])
        flags = [previous, *[reason == r for r in FEATURES[1:5]],
                 rng.random() < 0.43, previous and rng.random() < 0.35]
        # Each enabled channel independently has a chance to cause a failure.
        channels = [0.05, 0.09, 0.45, 0.14, 0.28, 0.65, 0.31, 0.23]
        inputs = [1, *map(int, flags)]
        failed = any(rng.random() < rate * x for x, rate in zip(inputs, channels))
        yield inputs, int(failed)


def predict(weights, inputs):
    return 1 / (1 + math.exp(-sum(w*x for w, x in zip(weights, inputs))))


def train(rows):
    weights = [0.0] * (1 + len(FEATURES))
    for epoch in range(24):
        step = 0.06 / (1 + epoch)
        for inputs, outcome in rows:
            error = outcome - predict(weights, inputs)
            for j, value in enumerate(inputs):
                weights[j] += step * (error * value - 0.0002 * weights[j])
    return [round(w, 6) for w in weights]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true", help="Update embedded model")
    args = parser.parse_args()
    training = list(scenarios(8000, 123))
    test = list(scenarios(2000, 456))
    weights = train(training)
    baseline = sum(y for _, y in training) / len(training)
    loss = sum((y-predict(weights, x))**2 for x, y in test)/len(test)
    flat = sum((y-baseline)**2 for _, y in test)/len(test)
    print(f"Synthetic holdout Brier score: {loss:.4f}; constant baseline: {flat:.4f}")
    if loss >= flat:
        raise SystemExit("Model failed the synthetic baseline check")
    model = dict(zip(["bias", *FEATURES], weights))
    path = Path(__file__).with_name("index.html")
    source = path.read_text(encoding="utf8")
    prefix = "const riskWeights="
    start = source.index(prefix) + len(prefix)
    end = source.index("\n", start)
    if args.write:
        path.write_text(source[:start]+json.dumps(model)+source[end:], encoding="utf8")
    elif json.loads(source[start:end]) != model:
        raise SystemExit("Embedded model differs. Review before running --write.")
