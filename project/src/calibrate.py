import numpy as np


def rate_counts(score, actual, threshold):
    pred = score >= threshold
    return (int((pred & actual).sum()), int((pred & ~actual).sum()),
            int((~pred & ~actual).sum()), int((~pred & actual).sum()))


def pick_threshold(score, actual):
    options = np.append(np.unique(score), np.nextafter(score.max(),np.inf))
    accuracy = []
    for threshold in options:
        tp, fp, tn, fn = rate_counts(score,actual,threshold)
        accuracy.append(.5*(tp/(tp+fn)+tn/(tn+fp)))
    return float(options[np.argmax(accuracy)]), float(max(accuracy))
