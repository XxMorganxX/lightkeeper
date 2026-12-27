// The revision of a task, worked out here as the service works it out.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { taskRevision } from '../../lightkeeper/common/task_digest.js';

const { cases } = JSON.parse(fs.readFileSync(new URL('../../lightkeeper/common/task_digest_cases.json', import.meta.url), 'utf8'));

test('javascript_and_python_give_a_task_the_same_revision', () => {
  assert.ok(cases.length >= 8);
  for (const { about, task, revision } of cases) assert.equal(taskRevision(task), revision, about);
});
