// SPDX-License-Identifier: Apache-2.0
//
// Profiles: route rules that a framework recipe adds and that the nginx
// file does not have.  A profile is used only when the "profile" option
// names it.  Each change it makes is reported as a note.

// From the Drupal how-to of the FreeUnit docs (howto/drupal.rst, the
// "routes" of the configuration).  Keep these lists equal to that page.
export const DRUPAL_PROFILE = Object.freeze({
  name: 'drupal',
  source: 'the FreeUnit Drupal how-to (howto/drupal.rst)',

  // First step of the recipe: "return": 404.  Globs, matched
  // case-sensitively.  "!*/.well-known/*" keeps RFC 5785 paths out of it.
  deny: Object.freeze([
    '!*/.well-known/*',
    '/vendor/*',
    '/core/profiles/demo_umami/modules/demo_umami_content/default_content/*',
    '*.engine',
    '*.inc',
    '*.install',
    '*.make',
    '*.module',
    '*.po',
    '*.profile',
    '*.sh',
    '*.theme',
    '*.tpl',
    '*.twig',
    '*.xtmpl',
    '*.yml',
    '*/.*',
    '*/Entries*',
    '*/Repository',
    '*/Root',
    '*/Tag',
    '*/Template',
    '*/composer.json',
    '*/composer.lock',
    '*/web.config',
    '*sql',
    '*.bak',
    '*.orig',
    '*.save',
    '*.swo',
    '*.swp',
    '*~',
  ]),

  // Second step: the PHP entry points, passed to the "direct" target.
  entryPoints: Object.freeze([
    '/core/authorize.php',
    '/core/core.api.php',
    '/core/globals.api.php',
    '/core/install.php',
    '/core/modules/statistics/statistics.php',
    '~^/core/modules/system/tests/https?\\.php',
    '/core/rebuild.php',
    '/index.php',
    '/index.php/*',
    '/update.php',
    '/update.php/*',
  ]),

  // Third step: every other .php URI answers 404.
  phpDeny: Object.freeze(['!/index.php', '!/index.php/*', '*.php']),

  // Entry points of the recipe that the DDEV add-on's drupal.json does not
  // list (freeunit-exp at c90832a).
  notInDdev: Object.freeze([
    '/core/authorize.php',
    '/core/core.api.php',
    '/core/globals.api.php',
    '/core/modules/statistics/statistics.php',
  ]),
});

export const PROFILES = Object.freeze({ drupal: DRUPAL_PROFILE });
