import numpy as np
import awkward as ak


def weighted(w, mask):
    values = ak.to_numpy(w[mask]).astype(np.float64)
    if not np.isfinite(values).all():
        raise ValueError("invalid generator weights")
    return dict(n=len(values), sumw=float(values.sum()), sumw2=float((values**2).sum()))
