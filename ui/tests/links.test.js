import { test } from 'node:test';
import assert from 'node:assert/strict';
import { isGithubUrl } from '../electron/links.js';

test('https github.com links may open in the default browser', () => {
  assert.equal(isGithubUrl('https://github.com/acme/web/pull/12'), true);
});

test('other schemes, hosts, ports and credentials are refused', () => {
  for (const url of ['http://github.com/acme/web/pull/12', 'https://github.com.evil.example/x', 'https://evil.example/github.com', 'https://user:pw@github.com/x', 'https://github.com:8443/x', 'file:///etc/passwd', 'javascript:alert(1)', 'not a url', '']) {
    assert.equal(isGithubUrl(url), false, url);
  }
});
