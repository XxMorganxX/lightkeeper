// The title that glides from Flow into the heading of where a press goes (lib/title_glide.js).
import test from 'node:test';
import assert from 'node:assert/strict';
import { headingFor, flight, isHeading } from '../web/lib/title_glide.js';

test('each_press_on_flow_has_the_heading_it_leads_to', () => {
  assert.equal(headingFor(null), '.fl-details h3'); // an agent opens its way in place
  assert.equal(headingFor('#job=jb_0123456789ab'), '#lantern-title-job');
  assert.equal(headingFor('#terminals=jb_0123456789ab'), '.terminals .term-window:not(.map-window) .term-title > span:not(.glyph)');
  assert.equal(headingFor('#today'), null);
});

test('only_the_heading_of_the_same_job_is_flown_to', () => {
  assert.equal(isHeading('Fix the cart', 'Fix the cart'), true);
  assert.equal(isHeading('Fix the cart — octo/demo', 'Fix the cart'), true);
  assert.equal(isHeading('Loading…', 'Fix the cart'), false);
  assert.equal(isHeading('', ''), false);
});

test('one_line_of_type_goes_from_one_size_and_place_to_the_other', () => {
  const fly = flight({ left: 10, top: 20, width: 80, size: 12 }, { left: 100, top: 40, width: 200, size: 24 });
  assert.deepEqual(fly, { size: 24, from: 'translate(10px, 20px) scale(0.5)', to: 'translate(100px, 40px) scale(1)' });
});

test('nothing_flies_from_or_to_what_is_not_on_screen', () => {
  const seen = { left: 0, top: 0, width: 10, size: 12 };
  assert.equal(flight({ ...seen, width: 0 }, seen), null);
  assert.equal(flight(seen, { ...seen, width: 0 }), null);
});
