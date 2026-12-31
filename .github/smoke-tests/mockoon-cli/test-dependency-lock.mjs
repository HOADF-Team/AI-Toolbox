import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const manifest = JSON.parse(readFileSync(new URL('./package.json', import.meta.url), 'utf8'));
const lock = JSON.parse(readFileSync(new URL('./package-lock.json', import.meta.url), 'utf8'));

assert.equal(manifest.overrides?.minimatch, '11.0.25');

const minimatchPackages = Object.entries(lock.packages).filter(([path]) =>
  path === 'node_modules/minimatch' || path.endsWith('/node_modules/minimatch')
);
assert.ok(minimatchPackages.length > 0, 'lockfile must contain minimatch');
for (const [path, entry] of minimatchPackages) {
  assert.equal(entry.version, '11.0.25', `${path} must remain on the patched minimatch release`);
  assert.equal(entry.dependencies?.['@isaacs/nonrecursive-glob-match'], '^1.1.13');
  assert.equal(entry.dependencies?.['brace-expansion'], '^5.1.6');
}

assert.equal(lock.packages['node_modules/@isaacs/nonrecursive-glob-match']?.version, '1.1.13');
assert.equal(lock.packages['node_modules/brace-expansion']?.version, '5.1.6');

console.log('Mockoon minimatch security lockfile regression: PASS');
