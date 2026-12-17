import pytest
import numpy as np
import awkward as ak
from suu.weights import weighted

@pytest.mark.parametrize("mask", [ak.Array([False]),ak.Array([False,None])[:1]])
def test_no_mc_survivors(mask):
    assert weighted(ak.Array([-3.]),mask) == {"n":0,"sumw":0.,"sumw2":0.}

@pytest.mark.parametrize("value",[np.nan,np.inf,-np.inf])
def test_selected_invalid_weights_fail(value):
    with pytest.raises(ValueError,match="invalid generator weights"):
        weighted(ak.Array([value]),ak.Array([True,None])[:1])

def test_signed_optional_mask():
    assert weighted(ak.Array([-2.,3.]),ak.Array([True,True,None])[:2]) == {"n":2,"sumw":1.,"sumw2":13.}
