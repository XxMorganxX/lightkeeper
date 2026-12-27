// Plays a film (SPEC, Films) of any subject: a button, then the video, or why there is none.
import { el } from './dom.js';

/**
 * @param {object} options
 * @param {(kind: string, id: string) => Promise<Blob>} options.fetchVideo
 * @param {() => void} options.redraw
 */
export function createFilmPlayer({ fetchVideo, redraw }) {
  const known = new Map(); // "kind:id" -> {state, url?, message?}

  async function open(kind, id) {
    const key = `${kind}:${id}`;
    if (known.has(key) && known.get(key).state !== 'error') return;
    known.set(key, { state: 'loading' });
    redraw();
    try {
      known.set(key, { state: 'ready', url: URL.createObjectURL(await fetchVideo(kind, id)) });
    } catch (err) {
      known.set(key, { state: 'error', message: err.plain || String(err) });
    }
    redraw();
  }

  /** The film's place on a page, or null when none was asked for. `film` is as the service lists it. */
  function view(kind, id, film) {
    if (!film) return null;
    if (film.outcome !== 'made') return el('p', { class: 'label', text: `No video: ${film.note}` });
    const now = known.get(`${kind}:${id}`) || {};
    if (now.state === 'ready') return el('video', { class: 'film', src: now.url, controls: true, autoplay: true, playsinline: true, dataset: { key: `film:${kind}:${id}` } });
    return el('div', { class: 'film-offer', dataset: { key: `film-offer:${kind}:${id}` } },
      el('button', { type: 'button', class: 'button small', disabled: now.state === 'loading', text: now.state === 'loading' ? 'Loading the video' : `Watch the video, ${Math.round(film.seconds)} seconds`, on: { click: () => open(kind, id) } }),
      now.state === 'error' ? el('p', { class: 'label', text: now.message }) : null);
  }

  return { view };
}
