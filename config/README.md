# Configs

* `incident.yaml`: SRE incident mode (Prometheus alert -> investigation -> RCA -> GitOps PR). Used by `abs-agent incident`.
* `default.yaml`: code-issue mode (fix an issue in a repository). Used by `abs-agent run`.
* `bash_only.yaml`, `default_backticks.yaml`, `coding_challenge.yaml`: variants of the code-issue mode.
* `default_mm_*.yaml`: code-issue mode for issues that include images.
* `exotic/`: niche configurations.
* `human/`: debug configs where a human types the commands instead of a model.
* `demo/`: configs for demonstrations.
