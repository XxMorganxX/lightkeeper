// One plan's film can be on Today, on its job's page and in the expanded plan at once.
// Only the one that can be seen plays, so no voice comes from a page behind another.

/** The films to pause: every playing one but the last that started among those in sight. */
export function filmsToPause(films, started = null) {
  const playing = films.filter((film) => film.playing);
  const seen = playing.filter((film) => film.inSight);
  const keep = seen.includes(started) ? started : seen[seen.length - 1];
  return playing.filter((film) => film !== keep);
}

export function pauseUnseenFilms(started = null, page = document) {
  const open = page.querySelector('dialog[open]');
  const films = [...page.querySelectorAll('video.film')].map((video) => ({
    video, playing: !video.paused, inSight: video.offsetParent !== null && (!open || open.contains(video)),
  }));
  for (const { video } of filmsToPause(films, films.find((film) => film.video === started) || null)) video.pause();
}
