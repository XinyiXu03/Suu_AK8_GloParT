# Use a private --directory outside the checkout.
from pathlib import Path
from suu.core import digest, read
from suu.jobs import plan

CATALOG = config["catalog"]
CONFIG = config["settings"]
ROOT = config["root"]
DATASET = config["dataset"]
settings = read(CONFIG)
if not settings["output"].startswith("root://"):
    settings["output"] = str(Path(settings["output"]).resolve())
recipe = plan(read(CATALOG), settings, settings["type"], dataset=DATASET, pilot=1)
prefix = digest([recipe["id"], str(Path(ROOT).resolve())])
validation = prefix + ".catalog.checked"
pilot = prefix + ".pilot.checked"

rule all:
    input: pilot

rule validate:
    input: CATALOG
    output: validation
    shell: "python -m suu validate --catalog {input:q} --dataset {DATASET:q} && touch {output:q}"

rule pilot:
    input: validation, CONFIG
    output: pilot
    shell: "python -m suu local --catalog {CATALOG:q} --config {CONFIG:q} --dataset {DATASET:q} --root {ROOT:q} --pilot 1 && touch {output:q}"

