import test from 'node:test';
import assert from 'node:assert/strict';
import { failureDetail, exitReason } from '../server/cli_failure.js';

test('says_what_the_cli_reported_when_it_answered_json_with_an_error', () => {
  const stdout = JSON.stringify({ is_error: true, result: 'Invalid API key · Please run /login' });
  assert.equal(failureDetail(stdout, ''), 'Invalid API key · Please run /login');
  assert.equal(exitReason(1, stdout, ''), 'claude exited 1: Invalid API key · Please run /login');
});

test('falls_back_to_the_last_line_of_stderr', () => {
  assert.equal(failureDetail('', 'warming up\nerror: unknown option --tools\n\n'), 'error: unknown option --tools');
});

test('keeps_it_to_one_short_line_without_control_characters', () => {
  const detail = failureDetail('', `bad\u001b[31m thing ${'x'.repeat(500)}`);
  assert.ok(detail.length <= 200);
  assert.doesNotMatch(detail, /[\u0000-\u001f]/);
});

test('says_only_the_exit_code_when_the_cli_said_nothing', () => {
  assert.equal(exitReason(1, '', ''), 'claude exited 1');
  assert.equal(exitReason(1, '{"is_error":false,"result":"fine"}', ''), 'claude exited 1');
});
