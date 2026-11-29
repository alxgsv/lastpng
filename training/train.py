"""Fit the 64-input LastPNG filter scorer from sampled candidate rows."""

import argparse
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
TEMPERATURE = 0.16


def probabilities(inputs, weights):
    hidden = np.maximum(0, inputs @ weights[:-48].reshape(64, 24) + weights[-48:-24])
    scores = inputs[:, :, 23] + hidden @ weights[-24:]
    logits = -scores / TEMPERATURE
    exp = np.exp(logits - logits.max(axis=1, keepdims=True))
    return exp / exp.sum(axis=1, keepdims=True), hidden


def gradient(inputs, hidden, score_gradient, output_weights):
    back = score_gradient[:, :, None] * output_weights * (hidden > 0)
    return np.concatenate(
        (
            (inputs.reshape(-1, 64).T @ back.reshape(-1, 24)).ravel(),
            back.sum(axis=(0, 1)),
            (score_gradient[:, :, None] * hidden).sum(axis=(0, 1)),
        )
    )


def fit(features, labels, importance, replay, output, checkpoint):
    initial = np.fromfile(checkpoint, dtype="<f4")
    # Two new inputs start at zero so the initial policy equals the teacher.
    weights = np.concatenate((initial[:-48], np.zeros(48, np.float32), initial[-48:]))
    teacher, _ = probabilities(replay, weights)
    mean = np.zeros_like(weights)
    variance = np.zeros_like(weights)
    rng = np.random.default_rng(599)
    step = 0
    for _ in range(12):
        batches = np.array_split(
            rng.permutation(len(labels)), (len(labels) + 255) // 256
        )
        for batch in batches:
            x = features[batch]
            p, hidden = probabilities(x, weights)
            p[np.arange(len(batch)), labels[batch]] -= 1
            ds = -p * (importance[batch, None] / (TEMPERATURE * len(batch)))
            grad = gradient(x, hidden, ds, weights[-24:])

            sample = rng.integers(len(replay), size=len(batch))
            x = replay[sample]
            p, hidden = probabilities(x, weights)
            ds = -4 * (p - teacher[sample]) / (TEMPERATURE * len(batch))
            grad += gradient(x, hidden, ds, weights[-24:])

            step += 1
            mean = 0.9 * mean + 0.1 * grad
            variance = 0.999 * variance + 0.001 * grad**2
            weights -= (
                0.00014
                * (mean / (1 - 0.9**step))
                / (np.sqrt(variance / (1 - 0.999**step)) + 1e-8)
            )
    weights.astype("<f4").tofile(output)
    print(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=HERE / "work/rows.npz")
    parser.add_argument("--output", type=Path, default=HERE / "work/higher.f32le")
    parser.add_argument("--teacher", type=Path, default=HERE / "work/teacher.f32le")
    args = parser.parse_args()
    args.output.parent.mkdir(exist_ok=True, parents=True)
    with np.load(args.data, allow_pickle=False) as data:
        fit(
            data["features"],
            data["labels"],
            data["importance"],
            data["replay"],
            args.output,
            args.teacher,
        )
