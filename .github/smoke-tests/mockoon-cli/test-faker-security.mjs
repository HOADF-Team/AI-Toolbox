import assert from 'node:assert/strict';
import { faker } from '@faker-js/faker';

// Reproduce the vulnerable nested-function property-resolution shape using
// a harmless global marker instead of executing any system or network action.
faker.rawDefinitions.test = () => () => {};
globalThis.__faker_cve_2026_73231_executed = false;

try {
  faker.helpers.fake(
    '{{test.constructor("globalThis.__faker_cve_2026_73231_executed = true")()}}'
  );
} catch {
  // A rejected/undefined expression is an acceptable patched behavior.
}

assert.equal(
  globalThis.__faker_cve_2026_73231_executed,
  false,
  'Faker fake() must not execute a Function-constructor payload'
);

console.log('CVE-2026-73231 harmless execution-marker regression: PASS');
