# Run with --directory pointing at a private workspace outside the source tree.
CATALOG = config["catalog"]
CONFIG = config["settings"]
ROOT = config["root"]
DATASET = config["dataset"]

rule all:
    input: "pilot.checked"

rule validate:
    input: CATALOG
    output: "catalog.checked"
    shell: "python -m suu validate --catalog {input:q} --dataset {DATASET:q} && touch {output:q}"

rule pilot:
    input: "catalog.checked", CONFIG
    output: "pilot.checked"
    shell: "python -m suu local --catalog {CATALOG:q} --config {CONFIG:q} --dataset {DATASET:q} --root {ROOT:q} --pilot 1 && touch {output:q}"
