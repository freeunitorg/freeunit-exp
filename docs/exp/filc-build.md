# Building FreeUnit with Fil-C

Status: first try, 2026-12-20. Fil-C 0.687 (https://fil-c.org/), FreeUnit at
`freeunitorg/freeunit` master `de90e363`, Linux x86_64.

Fil-C is a memory-safe implementation of C and C++. A memory error becomes a
"filc panic" with a stack of the check instead of silent damage. It is a tool
for tests here, not a way to run FreeUnit in production.

## Install (no root, own directory)

1. Download `filc-0.687-linux-x86_64.tar.xz` from the Fil-C release page
   (https://github.com/pizlonator/fil-c/releases) into an empty directory and
   unpack it there. Check the SHA-256 of the file against your own record.
2. Install `patchelf`, then run `./setup.sh` in the unpacked directory.
3. Test: compile a program that writes past the end of a `malloc` block with
   `<filc>/build/bin/clang`. It must stop with `filc safety error`.

The Fil-C slice has its own headers and libraries (musl). It cannot link
against system libraries, so FreeUnit is built without OpenSSL and PCRE2.

## Build

```sh
./configure --cc=<filc>/build/bin/clang --no-regex --no-pcre2 --tests
make -j8
make tests
./build/tests
```

## Result

Not reproduced by CI: the install, the test count and the panic text come from
one run on a development machine.

- `configure`, `make` (about 16 s) and `make tests`: no errors.
- `./build/tests`: 22 tests pass, then Fil-C stops the program in
  `nxt_http_parse_test` with `cannot read pointer with null object`.

## Finding: lvlhsh stores pointers as two 32-bit integers

The configure run of Fil-C printed `NXT_PTR_SIZE 8` (`build/include/nxt_auto_config.h`),
so the 64-bit arm was built: `NXT_LVLHSH_ENTRY_SIZE` is 3 (`src/nxt_lvlhsh.h:21`)
and the entry macros are the ones at `src/nxt_lvlhsh.c:103-110`:

```c
#define nxt_lvlhsh_entry_value(e)  (void *) (((uintptr_t) (e)[1] << 32) + (e)[0])
#define nxt_lvlhsh_set_entry_value(e, n)  (e)[0] = (uint32_t) (uintptr_t) n; ...
```

The first stop is in `nxt_http_field_hash_test()` (defined at
`src/nxt_http_parse.c:1170`; the failing read is the call at line 1176), called
from `nxt_lvlhsh_bucket_find()` (defined at `src/nxt_lvlhsh.c:228`; the call of
`proto->test()` is at line 247).

A pointer is cut into two integers and built again. The visible pointer stays
64-bit, and its capability (the object it may access) is invisible: in memory
it lives in a side allocation next to the object, in flight it is a pair of
words. A pointer rebuilt from two integers has a null capability.
This is a compatibility limit of Fil-C, not a logic error of FreeUnit, but it
stops every use of `nxt_lvlhsh` (routes, configuration, ports, fields).

## Next steps

1. Store the value as `void *` in the entry, only under a macro for Fil-C, and
   keep the 32-bit layout elsewhere. Take care: the bucket geometry comes from
   `NXT_LVLHSH_ENTRY_SIZE` (`NXT_LVLHSH_BUCKET_END`, `NXT_LVLHSH_BUCKET_SIZE`,
   `NXT_LVLHSH_MEMALIGN_SHIFT` in `src/nxt_lvlhsh.h`), and no CI check covers
   lvlhsh: `tools/perf/layout-check.sh` has no lvlhsh entry in
   `tools/perf/layout-structs.txt`, and the bucket is a `uint32_t` array that
   `pahole` cannot see. The unit tests are the only guard today. The change is
   wider than the two entry macros: it moves `NXT_LVLHSH_ENTRY_SIZE`,
   `NXT_LVLHSH_MEMALIGN_SHIFT`, the type of `nxt_lvlhsh_each_t.bucket` and the
   walkers that advance by the same stride, and the 32-bit branch builds the
   value the same way (`(void *) (e)[0]`), so it needs the same change. Note
   that `src/test/nxt_lvlhsh_test.c` passes because its callback compares
   `(uintptr_t) data` and never dereferences the rebuilt pointer.
2. Run the tests again and list the next stop. Repeat until the unit tests,
   then the fuzzers, run to the end.
3. Language modules need the Fil-C builds of the interpreters. Not tried.
