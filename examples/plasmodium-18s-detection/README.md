# plasmodium-18s-detection (synthetic)

A worked example, not a part of the package: three *Plasmodium* targets and an internal control in *Anopheles
gambiae* abdomen extracts. The package assumes none of it. Every value and sample name is synthetic.

The study's own policy is stated in `neutral_plan.json`: positive at Cq <= 40 with a low-level tier above 38, an
internal-control cap of 32 that protects negative calls only, three targets sharing an oligo group, and the claim
"abdominal infection prevalence" (not a sporozoite rate) and the consequence of a plate failure. Control sample names,
corrective actions, the standard-quantity tolerance and the review-only consequences come from the `starter` profile
the plan names.

`neutral_plan.json` is the file to edit; the rest of this directory is its compiled form:

```bash
cqgate plan compile examples/plasmodium-18s-detection/neutral_plan.json --out examples/plasmodium-18s-detection
cqgate validate examples/plasmodium-18s-detection/experiment.yaml
```

Plate exports are not kept here. Generate the matching synthetic ones, name their directory in the (uncommitted)
`config.local.yaml` as `data_root`, then ingest:

```bash
cqgate fixture generate --variant syn-core --out /tmp/cqgate-fixture
echo "data_root: /tmp/cqgate-fixture/syn-core/plates" > examples/plasmodium-18s-detection/config.local.yaml
cqgate ingest examples/plasmodium-18s-detection/experiment.yaml --out /tmp/cqgate-ingest
```
