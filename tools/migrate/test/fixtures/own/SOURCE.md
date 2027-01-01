# Source of these fixtures

Written for this converter. Same licence as the converter (Apache License
2.0, see `LICENSE` in the top folder). They are not copies of a real site.

- `rules.conf` + `rules-pool.conf`: one or more lines for each mapping rule
  that the public fixtures do not cover.
- `edge.conf` + `edge-pool.conf`: inputs the converter must refuse or
  report (unix listen, alias, return with a body, two servers, two pools).
- `clean.conf` + `clean-pool.conf`: a small input that converts with
  nothing left over (the CLI exits with 0).
- `not-converted.conf` + `not-converted-pool.conf`: each line marked
  `3.7: NAME` holds a directive from the "not converted" list. The test
  checks that each of these lines is in the not-converted list.
- `profile.conf`: input for the "drupal" profile. It has no PHP location
  and no front controller, one deny pattern that the recipe also has
  (`/vendor/*`) and one that it does not.
