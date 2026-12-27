// Counts as a person would write them.

const WORDS = ['no', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'eleven', 'twelve'];

/** 3 → "three"; past twelve the digits read better. */
export function countWord(count) {
  return Number.isInteger(count) && count >= 0 && count < WORDS.length ? WORDS[count] : String(count);
}

/** "3 notes", "1 note". */
export function plural(count, one, many) {
  return `${count} ${count === 1 ? one : many}`;
}
