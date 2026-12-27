// How strong a bird is. Never shown: it is only seen in how long a bird stays out before
// it tires. It grows with the bird's own life and with what the agents have finished. No page here.

import { NAMES } from './names.js';

const FEWEST_SECONDS_OUT = 13; // About as far as the middle of the page and back.
const MOST_SECONDS_OUT = 52;
const OLD_HOURS = 30; // A life in view, and a score, that each go about two thirds of the way.
const HIGH_SCORE = 60;
const POINTS = { merged: 3, delivered: 3, pr_open: 2, delivering: 2, in_review: 1, planned: 1 };
const COOKIE = 'lightkeeper_bird_lives';
const YEAR_SECONDS = 31536000;

/** What the agents have earned: most for work that was taken, some for work ready to be looked at. */
export function pointsFrom(jobs) {
  return jobs.reduce((sum, job) => sum + (POINTS[job.status] || 0), 0);
}

/** 0 for a bird on its first day with nothing done, towards 1 and never there. */
export function strengthOf(secondsAlive, points) {
  const life = 1 - Math.exp(-Math.max(0, secondsAlive || 0) / 3600 / OLD_HOURS);
  const work = 1 - Math.exp(-Math.max(0, points || 0) / HIGH_SCORE);
  return (life + work) / 2;
}

export const secondsOut = (strength) => FEWEST_SECONDS_OUT + (MOST_SECONDS_OUT - FEWEST_SECONDS_OUT) * strength;

/** `{ species: seconds lived in view }`. A cookie, because the app's port is new at each launch. */
export function readLives(cookies) {
  const found = String(cookies)
    .split(';')
    .map((part) => part.trim())
    .find((part) => part.startsWith(`${COOKIE}=`));
  const lives = {};
  for (const pair of (found || '').slice(COOKIE.length + 1).split('_')) {
    const [species, seconds] = pair.split('.');
    if (species in NAMES && /^\d{1,10}$/.test(seconds)) lives[species] = Number(seconds);
  }
  return lives;
}

export function livesCookie(lives) {
  const text = Object.entries(lives)
    .map(([species, seconds]) => `${species}.${Math.round(seconds)}`)
    .join('_');
  return `${COOKIE}=${text}; Path=/; SameSite=Strict; Max-Age=${YEAR_SECONDS}`;
}

/** What another window saved, plus what each bird has lived in this one since the last save. */
export function addLives(saved, since) {
  const lives = { ...saved };
  for (const [species, seconds] of Object.entries(since)) lives[species] = (lives[species] || 0) + seconds;
  return lives;
}
