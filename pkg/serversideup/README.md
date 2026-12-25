# Server Side Up image check

Server Side Up removed the `unit` variation from their PHP images after NGINX archived NGINX Unit. `unit-variation.patch` brings it back on FreeUnit. It is a draft and has not been sent to them (issue #212).

`check.sh` builds that variation from their current `main` and runs their image tests:

    pkg/serversideup/check.sh 1.37.3 8.5 trixie

The workflow `serversideup.yml` runs it for PHP 8.3 to 8.6. Start it by hand before a FreeUnit tag, with the release branch as `freeunit`. The weekly schedule is written there but commented out.

When it fails, the last lines of the job say which of these happened:

- **The patch does not apply.** They changed the files it touches. Rebase the patch.
- **The build or a test fails with a new FreeUnit.** Fix it here before the tag.
- **It fails with the last release, too.** Something changed on their side or in PHP.

Once they accept the variation, the script uses their copy. The patch can then be deleted.

The patch changes their files, which are under GPL-3.0. It is not part of FreeUnit.
