# generic-detection (synthetic)

A two-target detection set-up with no study-specific terms. Every value is synthetic.

`neutral_plan.json` is the file to edit; the rest of this directory is its compiled form:

```bash
cqgate plan compile examples/generic-detection/neutral_plan.json --out examples/generic-detection
cqgate validate examples/generic-detection/experiment.yaml
```

Plate exports are not kept here. Generate the matching synthetic ones, name their directory in the (uncommitted)
`config.local.yaml` as `data_root`, then ingest:

```bash
cqgate fixture generate --variant syn-generic --out /tmp/cqgate-fixture
echo "data_root: /tmp/cqgate-fixture/syn-generic/plates" > examples/generic-detection/config.local.yaml
cqgate ingest examples/generic-detection/experiment.yaml --out /tmp/cqgate-ingest
```
