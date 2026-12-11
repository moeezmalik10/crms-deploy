"""Why the model's F1 stays near 0.88 and what retraining can and cannot change.

Run from ids/: venv\\Scripts\\python.exe training\\analyze_f1_ceiling.py

Out-of-fold predictions on the simulated data, then: how many missed attack events are the first
or second attempt of a burst (when a rate feature cannot yet show anything), and how well whole
bursts are caught. Result on 2026-12-11: F1 0.8826 out of fold; 568 of 601 missed attack events
were the first or second attempt; attack bursts were caught 100% (brute force) and 98.6% (takeover),
while 72.8% of benign quick-retry bursts also raised an alert. Settings tried by cross-validation
(150-300 trees, depth 12 to unlimited, leaf size 1-4, max_features, probability threshold
0.30-0.70) scored 0.875-0.880, none above the shipped configuration.
"""
import sys, os
sys.path.insert(0, os.getcwd())
import numpy as np, pandas as pd
from training import train_combined_model as t
from training.simulate_attacks import generate_events
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.metrics import f1_score
from sklearn.ensemble import RandomForestClassifier
X, y, kind = t.build_simulated_dataset()
ev = generate_events()
print(len(ev), len(X), [e["kind"] for e in ev[:3]], list(kind[:3]))
F = t.ALL_TWELVE_FEATURES
ev = pd.DataFrame(ev)
assert len(ev) == len(X) and (ev["kind"].values == np.array(list(kind))).all()
oof = cross_val_predict(RandomForestClassifier(**t.MODEL_KWARGS), X[F], y,
                        cv=StratifiedKFold(5, shuffle=True, random_state=1), method="predict_proba")[:, 1] >= 0.5
print("event-level F1 (out of fold):", round(f1_score(y, oof), 4))
rate = X["login_attempts_per_minute"].values
miss = (oof == 0) & (y.values == 1)
fp = (oof == 1) & (y.values == 0)
print("missed attack events:", miss.sum(), "of which first or second attempt of a burst:", (miss & (rate <= 2)).sum())
print("false alarms:", fp.sum(), "of which in a quick-retry burst:", (fp & (ev["kind"].values == "benign_quick_retry")).sum())
# a burst = same ip+email+kind, consecutive in time
ev["flag"] = oof
ev["burst"] = (ev[["ip", "email", "kind"]].ne(ev[["ip", "email", "kind"]].shift()).any(axis=1)).cumsum()
b = ev[ev["kind"].isin(["attack_bruteforce", "attack_takeover_combo", "benign_quick_retry"])].groupby(["burst", "kind"])["flag"].any().reset_index()
print(b.groupby("kind")["flag"].agg(["mean", "count"]).round(3))
