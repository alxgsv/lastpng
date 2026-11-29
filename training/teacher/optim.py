"""Optimizers for the selected 47-, 53- and 62-input training stages."""

import numpy as np


def fit_initial(data):
    x = np.concatenate([a for a, _ in data]).astype(float)
    y = np.concatenate([b for _, b in data])
    base = x[:, :, 23].copy()
    mu = x.mean(axis=(0, 1))
    sd = np.maximum(0.03, x.std(axis=(0, 1)))
    x = (x - mu) / sd
    rng = np.random.default_rng(711)
    w = [rng.normal(0, 0.12, (47, 24)), np.zeros(24), np.zeros(24)]
    m = [np.zeros_like(a) for a in w]
    v = [a.copy() for a in m]
    step = 0
    for epoch in range(5):
        for ix in np.array_split(rng.permutation(len(x)), 12):
            xx = x[ix]
            h = np.maximum(0, xx @ w[0] + w[1])
            pred = base[ix] + h @ w[2]
            err = pred - y[ix]
            err -= err.mean(axis=1, keepdims=True)
            g = np.clip(err, -0.1, 0.1) / err.size
            g -= g.mean(axis=1, keepdims=True)
            dh = g[:, :, None] * w[2] * (h > 0)
            grads = [
                xx.reshape(-1, 47).T @ dh.reshape(-1, 24),
                dh.sum(axis=(0, 1)),
                (g[:, :, None] * h).sum(axis=(0, 1)),
            ]
            step += 1
            for i, grad in enumerate(grads):
                m[i] = 0.9 * m[i] + 0.1 * grad
                v[i] = 0.999 * v[i] + 0.001 * grad**2
                w[i] -= (
                    0.001
                    * (m[i] / (1 - 0.9**step))
                    / (np.sqrt(v[i] / (1 - 0.999**step)) + 1e-8)
                )
    matrix = w[0] / sd[:, None]
    return np.r_[matrix.ravel(), w[1] - mu @ matrix, w[2]].astype(np.float32)


def update(net, avg, var, step, observations, rng, trainable=slice(None)):
    dim = observations[0][0].shape[-1]
    for batch in np.array_split(rng.permutation(len(observations)), 12):
        x = np.asarray([observations[j][0] for j in batch], dtype=float)
        target = np.asarray([observations[j][1] for j in batch])
        hidden = np.maximum(0, x @ net[:-48].reshape(dim, 24) + net[-48:-24])
        err = x[:, :, 23] + hidden @ net[-24:] - target
        err -= err.mean(axis=1, keepdims=True)
        ds = np.clip(err, -0.1, 0.1) / err.size
        ds -= ds.mean(axis=1, keepdims=True)
        dh = ds[:, :, None] * net[-24:] * (hidden > 0)
        grad = np.r_[
            (x.reshape(-1, dim).T @ dh.reshape(-1, 24)).ravel(),
            dh.sum(axis=(0, 1)),
            (ds[:, :, None] * hidden).sum(axis=(0, 1)),
        ]
        step += 1
        avg[:] = 0.9 * avg + 0.1 * grad
        var[:] = 0.999 * var + 0.001 * grad**2
        net[trainable] -= (
            0.00012
            * (avg[trainable] / (1 - 0.9**step))
            / (np.sqrt(var[trainable] / (1 - 0.999**step)) + 1e-8)
        )
    return step


def fit_rows(net, X, Y, stage):
    net = net.copy()
    rate = 0.00012 if stage == 1 else 0.00006
    rng = np.random.default_rng(5121 + stage)
    avg = np.zeros(net.size)
    var = avg.copy()
    step = 0
    for epoch in range(232 if stage == 1 else 32):
        for batch in np.array_split(rng.permutation(len(X)), (len(X) + 127) // 128):
            x = X[batch]
            target = Y[batch]
            h = np.maximum(0, x @ net[:-48].reshape(53, 24) + net[-48:-24])
            err = x[:, :, 23] + h @ net[-24:] - target
            err -= err.mean(axis=1, keepdims=True)
            ds = np.clip(err, -0.1, 0.1) / err.size
            ds -= ds.mean(axis=1, keepdims=True)
            dh = ds[:, :, None] * net[-24:] * (h > 0)
            grad = np.r_[
                (x.reshape(-1, 53).T @ dh.reshape(-1, 24)).ravel(),
                dh.sum(axis=(0, 1)),
                (ds[:, :, None] * h).sum(axis=(0, 1)),
            ]
            step += 1
            avg = 0.9 * avg + 0.1 * grad
            var = 0.999 * var + 0.001 * grad**2
            net -= (
                rate
                * (avg / (1 - 0.9**step))
                / (np.sqrt(var / (1 - 0.999**step)) + 1e-8)
            )
    return net


def score(x, net):
    h = np.maximum(0, x @ net[:-48].reshape(x.shape[-1], 24) + net[-48:-24])
    return x[:, :, 23] + h @ net[-24:]


def distill(teacher, X, Y):
    net = np.r_[teacher[:-48], np.zeros(216, np.float32), teacher[-48:]]
    rng = np.random.default_rng(905)
    rate = 0.001
    step = 0
    avg = np.zeros_like(net)
    var = avg.copy()
    for epoch in range(35):
        for batch in np.array_split(rng.permutation(len(X)), (len(X) + 255) // 256):
            x = X[batch]
            h = np.maximum(0, x @ net[:-48].reshape(62, 24) + net[-48:-24])
            err = x[:, :, 23] + h @ net[-24:] - Y[batch]
            ds = (err - err.mean(axis=1, keepdims=True)) / err.size
            dh = ds[:, :, None] * net[-24:] * (h > 0)
            grad = np.r_[
                (x.reshape(-1, 62).T @ dh.reshape(-1, 24)).ravel(),
                dh.sum(axis=(0, 1)),
                (ds[:, :, None] * h).sum(axis=(0, 1)),
            ]
            step += 1
            avg = 0.9 * avg + 0.1 * grad
            var = 0.999 * var + 0.001 * grad**2
            net -= (
                rate
                * (avg / (1 - 0.9**step))
                / (np.sqrt(var / (1 - 0.999**step)) + 1e-8)
            )
    return net
