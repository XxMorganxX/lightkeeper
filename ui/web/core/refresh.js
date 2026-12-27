/** Reads something now and again every `seconds`. */
export function keepFresh(load, seconds) {
  load();
  setInterval(load, seconds * 1000);
}
