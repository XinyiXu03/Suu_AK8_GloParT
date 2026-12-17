"""Single source of HLT routing for arrays and scalar verification."""

import re

MU = ("Mu50", "HighPtTkMu100", "CascadeMu100")
EE = "DoubleEle33_CaloIdL_MW"
CROSS = "Mu37_Ele27_CaloIdL_MW"
PATHS = (*MU, EE, CROSS)
FLAGS = (
    "goodVertices",
    "globalSuperTightHalo2016Filter",
    "EcalDeadCellTriggerPrimitiveFilter",
    "BadPFMuonFilter",
    "BadPFMuonDzFilter",
    "hfNoisyHitsFilter",
    "eeBadScFilter",
    "ecalBadCalibFilter",
)


def primary(dataset):
    match = re.fullmatch(
        r"/(EGamma[01]|Muon[01]|MuonEG)/Run2024[C-I]-[^/]+/NANOAOD", dataset
    )
    if not match:
        raise ValueError("invalid data DAS identity")
    return match[1]


def bits(get):
    return get(MU[0]) | get(MU[1]) | get(MU[2]), get(EE), get(CROSS)


def channel_mask(channel, mu, ee, cross):
    return (
        ((channel == 0) & ee) | ((channel == 1) & (mu | cross)) | ((channel == 2) & mu)
    )


def owner(channel, mu, ee, cross):
    if not channel_mask(channel, mu, ee, cross):
        raise ValueError("channel trigger mismatch")
    return "EGamma" if channel == 0 else "Muon" if mu else "MuonEG"


def accepts(dataset, channel, *fired):
    return primary(dataset).rstrip("01") == owner(channel, *fired)
