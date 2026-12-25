# generic-detection (synthetic)

A two-target detection set-up with no study-specific terms. Every value is synthetic.

`neutral_plan.json` is the file to edit; the rest of this directory is its compiled form:

```bash
qpkg plan compile examples/generic-detection/neutral_plan.json --out examples/generic-detection
qpkg validate examples/generic-detection/experiment.yaml
```

Plate exports are not kept here. Generate the matching synthetic ones, name their directory in the (uncommitted)
`config.local.yaml` as `data_root`, then ingest:

```bash
qpkg fixture generate --variant syn-generic --out /tmp/qpkg-fixture
echo "data_root: /tmp/qpkg-fixture/syn-generic/plates" > examples/generic-detection/config.local.yaml
qpkg ingest examples/generic-detection/experiment.yaml --out /tmp/qpkg-ingest
```
