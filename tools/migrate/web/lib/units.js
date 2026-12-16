// SPDX-License-Identifier: Apache-2.0
//
// Time and size values of nginx and php-fpm.

const NGINX_TIME = { ms: 1, s: 1000, m: 60000, h: 3600000, d: 86400000, w: 604800000, M: 2592000000, y: 31536000000 };

// nginx time ("30", "30s", "10m", "1h30m", "500ms") to milliseconds.
// Returns null when the value is not a time.
export function nginxTimeMs(value) {
  if (!/^(\d+(ms|s|m|h|d|w|M|y)?)+$/.test(value)) return null;
  let total = 0;
  const re = /(\d+)(ms|s|m|h|d|w|M|y)?/g;
  let m;
  while ((m = re.exec(value)) !== null) {
    total += Number(m[1]) * NGINX_TIME[m[2] || 's'];
  }
  return total;
}

// nginx time in whole seconds, or null when it is not whole seconds.
export function nginxTimeSeconds(value) {
  const ms = nginxTimeMs(value);
  if (ms === null || ms % 1000 !== 0) return null;
  return ms / 1000;
}

// nginx size ("8m", "16k", "1g", "1024") to bytes, or null.
export function nginxSizeBytes(value) {
  const m = /^(\d+)([kKmMgG])?$/.exec(value);
  if (!m) return null;
  const mult = { k: 1024, m: 1048576, g: 1073741824 }[(m[2] || '').toLowerCase()] || 1;
  return Number(m[1]) * mult;
}

// php-fpm time ("30", "30s", "10m", "1h", "1d") to seconds, or null.
export function fpmTimeSeconds(value) {
  const m = /^(\d+)(s|m|h|d)?$/.exec(value.trim());
  if (!m) return null;
  return Number(m[1]) * { s: 1, m: 60, h: 3600, d: 86400 }[m[2] || 's'];
}

// A positive or zero integer, or null.
export function intValue(value) {
  return /^\d+$/.test(String(value).trim()) ? Number(value) : null;
}
