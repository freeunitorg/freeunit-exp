# FreeUnit reference Helm chart

A small chart that runs FreeUnit the way `pkg/docker/README.md` ("Read-only
root file system") says it can run: the configuration is part of the
stored state, the root file system is read-only and `unitd` is not root.
It is a reference to copy from, not a published chart yet (freeunit-exp#171).

```bash
helm install web pkg/helm/freeunit
kubectl port-forward svc/web-freeunit 8080:80
curl -i http://127.0.0.1:8080/
```

A Python application on the same pod: `-f pkg/helm/freeunit/ci/python-values.yaml`.

## What the pod looks like

| Path | Volume | Why |
|------|--------|-----|
| `/` | image, `readOnlyRootFilesystem: true` | |
| `/var/lib/unit/conf.json` | ConfigMap (projected, read-only) | `unitd` loads it at start. The entrypoint is not used: `/docker-entrypoint.d/` needs a writable state. |
| `/var/lib/unit/certs/<name>` | Secret (`certificates`) | TLS bundles, named by `<name>` in the configuration. |
| `/var/lib/unit/scripts/<name>` | ConfigMap (`scripts`) | njs modules. |
| `/var/run` | emptyDir | control socket and pid file at their default paths. |
| `/var/tmp` | emptyDir | request bodies larger than `body_buffer_size`. |
| `appFiles.mountPath` (`/www`) | ConfigMap (`appFiles.files`) | small applications; mount real code with `extraVolumes`. |

The pod runs as `999:999` (the `unit` user of the image) with every
capability dropped, `allowPrivilegeEscalation: false` and the
`RuntimeDefault` seccomp profile.  An emptyDir is world-writable, so it
needs no `chown`.  The projected volume gives the files group `999`
(`fsGroup`) and mode `0440`, so the keys in `certs/` stay unreadable for
others.

The ConfigMap also holds an empty `keep`, projected as `certs/.keep` and
`scripts/.keep`.  It makes the two directories exist: `unitd` cannot create
them on a read-only state and would log alerts at each start.  Both stores
skip names that start with `.`.

## Consequences

- **The configuration changes only by `helm upgrade`.**  A change through
  the control API is applied, answers 500 (`Failed to store the
  configuration.`) and is gone at the next restart.  A change of `config`
  changes the pod template checksum and rolls the Deployment.
- **A configuration that fails still starts `unitd`**, with an empty
  configuration.  That is why the probes go to the application port.  A
  status endpoint for probes is FreeUnit #460.
- **Values merge.**  `config` in your values is merged into the default
  one, so drop default keys you do not want with `null` (the Python example
  drops `routes`).
- **The listener port is `containerPort`** (8080 by default): `unitd` does
  not run as root, so it cannot bind a port below 1024.
- **Stop.**  Kubernetes sends SIGTERM.  A graceful stop is FreeUnit
  #1014/#1015 (SIGQUIT); until then add a `preStop` sleep in `lifecycle` if
  in-flight requests matter.

## Options for later releases

These values exist now so that the chart does not change shape when the
options land.  On an image tag `1.37.x` or older the chart refuses to
render them; other tags (`latest-*`, a build) pass unchecked.

| Value | `unitd` option | Pull request |
|-------|----------------|--------------|
| `unitd.configMode: file` | `--config /etc/unit/conf.json`; the state becomes an emptyDir | freeunit #994 |
| `unitd.pid: none` | `--pid none` | freeunit #992 |
| `unitd.control: none` | `--control none` | freeunit #993 |
| `unitd.control: unix:@unit-control` | abstract control socket | freeunit #983, 1.38.0 |

`hostUsers: false` runs the pod in a user namespace where the cluster supports it.
Whether the `isolation` options of applications work there is not tested
yet (freeunit-exp#171).

## Test

`.github/workflows/helm-kind.yml` lints the chart, checks that the options
above fail on 1.37, then installs both value sets on a kind cluster and runs
`ci/kind-test.sh`.  The script works on any disposable cluster:

```bash
pkg/helm/freeunit/ci/kind-test.sh fu-min
pkg/helm/freeunit/ci/kind-test.sh fu-py 'uid 999' -f pkg/helm/freeunit/ci/python-values.yaml
```

It checks that the Service answers, that `unitd` runs as 999, that `/` and
`/var/lib/unit` are read-only, that the log has no `[alert]`, that a 64 KiB
body is served and that a PUT to the control API answers 500.
