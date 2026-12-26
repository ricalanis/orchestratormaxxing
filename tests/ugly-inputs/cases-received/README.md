# Received cases

Reproducing inputs handed over by another thread or taken from an incident, in
the shared case format, one JSON file each. `origin` says where a case came
from (`dataflow-sweep`, `incident:<ref>`); it is never `synthetic`. The runner
loads this directory next to `cases/`, and `gen.py` never writes here.
