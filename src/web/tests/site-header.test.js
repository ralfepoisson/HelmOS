'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const webRoot = path.resolve(__dirname, '..');
const headerTemplate = fs.readFileSync(
  path.join(webRoot, 'app/shared/components/site-header/site-header.template.html'),
  'utf8'
);
const styles = fs.readFileSync(path.join(webRoot, 'assets/styles/main.css'), 'utf8');

test('header brand remains legible against the dark navigation surface', () => {
  assert.match(styles, /\.brand-lockup\s*{[^}]*color:\s*#fff(?:fff)?\s*;/s);
  assert.match(styles, /\.brand-lockup:(?:hover|focus)[^{]*{[^}]*color:\s*#fff(?:fff)?\s*;/s);
});

test('header exposes a visible Login link at the canonical app subdomain', () => {
  assert.match(
    headerTemplate,
    /<a\s+class="[^"]*header-login[^"]*"\s+href="https:\/\/app\.helm-os\.ai\/"[^>]*>\s*Login\s*<\/a>/s
  );
  assert.match(headerTemplate, /class="[^"]*header-login[^"]*"[^>]*target="_self"/s);
});
