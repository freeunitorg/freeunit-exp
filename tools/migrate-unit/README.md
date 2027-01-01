# unit2freeunit: what changes for my NGINX Unit config

Reads a config of NGINX Unit and lists what changes for it in FreeUnit
1.37.4. It does not change the config.

Plain JavaScript, no dependencies. Needs Node.js 22 or later.

```console
$ curl --unix-socket /var/run/control.unit.sock http://localhost/config > config.json
$ node bin/unit2freeunit.mjs --from 1.34.2 config.json
```

`--from` is the version that runs now (`unitd --version`). `--json` prints
JSON.

| Exit code | Meaning |
|---|---|
| 0 | Nothing in the config is affected. |
| 1 | Usage, file or JSON error. |
| 2 | Some behaviour or default changes. Read the list. |
| 3 | FreeUnit refuses a value. Correct it before the upgrade. |

## Refused values

FreeUnit refuses some values that NGINX Unit accepts. This matters most when
you upgrade in place and keep the state directory:

- **NO config**: `unitd` starts, but with an empty config. The site is down.
- **kept**: `unitd` uses the old value and logs a warning. The control API
  refuses each update until you correct the value.

| Value | Since | Upgrade in place |
|---|---|---|
| An empty string or a NUL byte in `user`, `group`, `working_directory`, `stdout`, `stderr`, `executable`, `home`, `options.file`, and other paths | 1.36.0 | NO config |
| `isolation.rootfs` that is not absolute, or is the same as `/` | 1.36.0 | NO config |
| A bad character in the name or value of a `response_headers` item | 1.36.0 | NO config |
| `telemetry.batch_size` over 65536 | 1.36.0 | NO config |
| A NUL byte in `isolation.cgroup.path` | 1.36.0 | NO config |
| A NUL byte in `index` | 1.37.0 | NO config |
| A negative or too large number in timeouts, sizes and `limits` | 1.37.1 | kept |
| `Content-Length` or `Transfer-Encoding` in `response_headers` | 1.37.2 | kept |
| `compression` without `compressors` | 1.37.2 | kept |
| A `host` pattern with a wildcard inside a label that is not ASCII | 1.37.2 | kept |

## Values to correct before 1.38

FreeUnit 1.37.4 accepts these values and logs a warning:

| Value | In 1.38 |
|---|---|
| An empty string or a NUL byte in `module` or `callable` of a Python application | refused |
| A number out of range in `uidmap` or `gidmap` | refused |
| An entry of `access.filesystem` that is not a string or has a NUL byte | refused |
| An escape from `\x80` to `\xff` in a route regex | matches other requests |
| `source` or `destination` such as `10.0.0/8` | the same: it does not match that network |

Check the last two first: a rule that denies access may not work.

## Other changes

The tool also lists changed defaults and behaviour (`idle_timeout`,
`listen_threads`, variables in `rewrite` and `pass`, headers of a `fallback`,
and more), and changes that a config does not show (package names, images,
paths, control socket).

## What it does not do

- It is **not a validator**. Only a real `unitd` can say that a config is
  valid. Send the config to a throwaway `unitd` of the new version before
  you upgrade.
- It does not list changes before NGINX Unit 1.35.0. It prints a note.
- It lists changes that can break or surprise a site, not each bug fix. Read
  `CHANGES` too.

## Tests

```console
$ npm test
$ node scripts/verify.mjs PATH/TO/unitd PATH/TO/modules
```

`verify.mjs` asks a real `unitd` with the PHP module about each fixture. The
`PUT` must answer 400 at the path that the tool names. Then `unitd` starts
with the fixture as its stored config, and the config must be lost or kept,
as the tool says. With `unitd` 1.37.4 or later, the log must also have the
warnings that the tool names. CI does this for each pull request that changes the tool
or the config validator.

With `--old` and NGINX Unit 1.35.0, it checks that NGINX Unit accepts the same
values. CI does not do this: run it by hand when you add a fixture.

`test/fixtures/other-modules.json` is not sent to `unitd`: it needs modules
and build options that the CI build does not have. The rules for Java,
WebAssembly, Python and telemetry come from `CHANGES` and
`src/nxt_conf_validation.c` only.

After a FreeUnit release: read `CHANGES`, add the rules and fixtures, and set
`TARGET` in `src/check.js`. All fixtures are written for this tool.
