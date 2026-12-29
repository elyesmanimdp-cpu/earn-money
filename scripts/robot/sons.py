"""Fond sonore « Calcul » (bips façon réveil + basse douce) et petite fête (applaudissements, trompette, confettis, fanfare)."""
import numpy as np

def fond(dur, fete_t=None, SR=48000):
    n = int(SR * dur); t = np.arange(n) / SR; r = np.random.default_rng(1); bed = np.zeros(n)
    env = lambda x, a, rr: np.minimum(1, np.maximum(x, 0) / a) * np.exp(-np.maximum(x, 0) / rr) * (x >= 0)
    for st in np.arange(0, dur, .125):
        if r.random() < .55:
            a = int(st * SR); x = np.arange(min(int(.15 * SR), n - a)) / SR
            bed[a:a + len(x)] += np.sign(np.sin(2 * np.pi * r.choice([1200, 1600, 2000, 2400, 3000]) * x)) * env(x, .001, .03) * .12
    for st in np.arange(0, dur, .5):
        a = int(st * SR); x = np.arange(min(SR, n - a)) / SR
        bed[a:a + len(x)] += np.sin(2 * np.pi * (55 + 40 * np.exp(-x * 30)) * x) * env(x, .002, .25) * .7
    bed += sum(np.sin(2 * np.pi * 440 * 2 ** ((m - 69) / 12) * t) * .12 for m in (45, 52, 60, 64))
    bed = bed / np.abs(bed).max() * .16 * np.minimum(1, np.minimum(t / 1.0, (dur - t) / 2.0))
    y = np.stack([bed, bed], 1)
    if fete_t is not None and fete_t < dur - 3.5:
        y[int((fete_t - .2) * SR):int((fete_t + 3.2) * SR)] *= .4
        y += _fete(n, fete_t, SR) * .5
    return y

def _fete(n, t0, SR):
    y = np.zeros((n, 2)); rng = np.random.default_rng(7)
    def add(sig, at, pan=0.0):
        a = int(at * SR); b = min(n, a + len(sig))
        if a < n: y[a:b, 0] += sig[:b - a] * (1 - pan); y[a:b, 1] += sig[:b - a] * (1 + pan)
    tt = lambda d: np.arange(int(SR * d)) / SR
    d = 3.2; t = tt(d); cl = np.zeros(len(t))
    for c in rng.uniform(0, d, 2600):
        i = int(c * SR)
        if i + 600 < len(t): cl[i:i + 600] += rng.standard_normal(600) * np.exp(-np.arange(600) / 90)
    cl *= np.minimum(1, t / .3) * np.exp(-np.maximum(0, t - 1.5) / .8)
    add(cl * .05, t0, -.2); add(np.roll(cl, 900) * .05, t0, .2)
    t = tt(.7); f = 520 + 380 * np.minimum(1, t / .25)
    add(np.sign(np.sin(2 * np.pi * np.cumsum(f) / SR)) * np.exp(-np.maximum(0, t - .5) / .1) * .18, t0 - .05, .3)
    for k, at in enumerate((0, .25, .55)):
        t = tt(.25); add(rng.standard_normal(len(t)) * np.exp(-t / .03) * .5, t0 + at, (-.5, .5, 0)[k])
    for k, m in enumerate((72, 76, 79, 84)):
        t = tt(.5 if k < 3 else 1.0); fr = 440 * 2 ** ((m - 69) / 12)
        add(sum(np.sin(2 * np.pi * fr * h * t) / h for h in (1, 2, 3, 4)) * np.minimum(1, t / .02) * np.exp(-t / (.25 if k < 3 else .6)) * .12, t0 + .15 + k * .16)
    return y / max(1e-9, np.abs(y).max()) * .85
