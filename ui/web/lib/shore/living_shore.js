// The living shore at the foot of the sidebar: puts the current scene in the page,
// fades to the next one, and draws only while it can be seen. A button lets it grow over the page;
// the pointer wipes holes in the part that covers the page, and enough of them send it back. Now and then one of
// its birds flies out through the page. Left alone, it slowly grows by itself.
import { createAwake } from '../awake.js';
import { icon } from '../icons.js';
import { createBirdWatch } from './bird_watch.js';
import { areaBox, columnArea, extendedArea, isNearExtension, isOver, opensAt, sceneInWindow, topOfView } from './extent.js';
import { createEdgeFog } from './edge_fog.js';
import { createFog } from './fog.js';
import { harbour } from './harbour.js';
import { headland } from './headland.js';
import { createIdleGrowth, createTimeAway, reachFor } from './idle_growth.js';
import { wayThrough } from './outing.js';
import { cardsOnPage, createPageAir, isOpen } from './page_air.js';
import { birdShows } from './passage.js';
import { sizeAt } from './flock.js';
import { nextBird, sceneAt } from './rotation.js';
import { HOME_AREA, SCENE, createShore } from './shore.js';
import { addLives, livesCookie, readLives, secondsOut, strengthOf } from './stamina.js';
import { storm } from './storm.js';
import { createWindowFog, cutRound } from './window_fog.js';

const SCENES = { headland, storm, harbour };
const FADE_MS = 1600; // As long as the fade in dashboard.css.
const STILL_AFTER_SECONDS = 9; // How far into the scene the still picture is taken.
const REDRAW_AFTER_MS = 160; // The picture stretches while the sidebar is dragged and is redone after.
const LAMP_REACH = 13;
const TRY_AGAIN_SECONDS = 5;
const SAVE_LIVES_SECONDS = 60;
const EDGE_SECONDS = { busy: 1 / 12, calm: 1 / 2 }; // Between two drawings of the rim.
const SWEPT_SECONDS = 0.6; // For this long after the pointer last wiped, no bird's card covers what it cleared.
const UNSEEN_SECONDS = 1; // With this long between two frames, the window was covered.
const GAZE = { far: 5, down: 1.4, rim: 3.5, over: 700, seconds: 0.7 }; // Through the window: the most the far sky moves, in picture units, and the rim, in pixels; how far off the pointer counts in full, and how soon.
const SWAY = { most: 0.35, seconds: 26 }; // With no pointer to follow, it drifts by itself.
const BIRD_BODY = 4.4; // Half a bird's height, in picture units for each unit of its size.

/**
 * Returns `{ show(look), extend(), earned(points) }`. Call `show` with 'day' or 'night' as often as
 * you like. The scene grows over the page with `overPage`, and otherwise only up the sidebar.
 * `earned` is what the agents have finished, which makes the birds stronger.
 */
export function createLivingShore(container, { sceneMinutes, rareBirdChance, overPage, extendedScale, nearPixels, outingMinutes, idleSeconds, idleGrowthMinutes, wipePixels, wipeShare, framesPerSecond = { busy: 30, calm: 6 } }) {
  const awake = createAwake({ document, window });
  const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const margin = overPage ? nearPixels : 0; // Beside the sidebar is the page, which the fog is not over.
  const pause = () => outingMinutes * 60 * (0.5 + Math.random());
  let current = null;
  let visible = false;
  let extended = null; // `{ home, box, byItself }` while the scene is larger than its place.
  let armed = false; // Whether the pointer wipes the scene away.
  let lastBox = null; // Where the scene last reached to, while its fog goes back.
  const gaze = { x: 0, y: 0 }; // Where the window is looked through from, each way from -1 to 1.
  let watched = 0;
  let lie = { size: 1, sunk: 0 }; // How the scene lies in the sidebar. It stays while the fog is out.
  let area = HOME_AREA; // How much of the world is drawn: always all there is room for, so that the sidebar's part never changes.
  const timeAway = createTimeAway({ now: () => performance.now(), hasFocus: () => document.hasFocus() });
  let redraw = 0;
  let sinceWiped = SWEPT_SECONDS;
  let pointer = null; // Where it is in the window, while it is in it.
  const idle = createIdleGrowth({ waitSeconds: idleSeconds, growSeconds: idleGrowthMinutes * 60 });
  let untilOuting = pause();
  let outing = null;
  let points = 0;
  let lived = {}; // Seconds each bird has been in view since they were last saved.
  let sinceSaved = 0;

  const stage = document.createElement('div');
  stage.className = 'shore-stage';
  stage.setAttribute('aria-hidden', 'true');
  const fog = createFog(container, { wipePixels, inColumn: !overPage });
  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.className = 'shore-size';
  toggle.append(icon('expand', 14));
  const pane = document.createElement('div');
  pane.className = 'shore-pane';
  pane.append(stage);
  container.append(pane, toggle);
  if (!overPage) container.dataset.window = ''; // For dashboard.css.
  const edge = overPage ? createEdgeFog(container) : createWindowFog(container); // The first is hidden by dashboard.css while the scene is out over the page.

  /** The shore's place in the window, and how wide the scene is there. */
  function place() {
    const { left, right, top, bottom, width } = container.getBoundingClientRect();
    return { left, right, top, bottom: bottom + lie.sunk, width: width * lie.size };
  }

  function label() {
    const words = extended ? 'Shrink the scene' : 'Extend the scene';
    toggle.title = words;
    toggle.setAttribute('aria-label', words);
    toggle.setAttribute('aria-expanded', String(Boolean(extended)));
  }
  label();

  /** All the scene could cover from where it is now, or null when there is no room. */
  function roomToGrow({ name } = current) {
    const home = place();
    if (!home.width) return null;
    const wide = overPage ? extendedArea(home, { width: window.innerWidth }, SCENES[name].beyond.area, extendedScale) : columnArea(home);
    return wide && { home, area: wide, box: areaBox(home, wide) };
  }

  /** `pulled` is a drag from the sidebar's edge: the pointer is already there, so it must leave first. */
  function extend({ pulled = false, byItself = false } = {}) {
    const room = extended || !current ? null : roomToGrow();
    if (!room) return;
    const { home } = room;
    clearTimeout(redraw);
    current.shore.setBirdsApart(true);
    area = room.area;
    lastBox = room.box;
    stage.querySelectorAll('.leaving').forEach((canvas) => canvas.remove()); // Drawn for the sidebar only.
    extended = { home, box: lastBox, byItself };
    armed = !pulled;
    container.dataset.extended = '';
    fit(current);
    current.shore.showWhole(true);
    current.shore.draw();
    fog.rollOut(home, lastBox);
    if (byItself) fog.fadeInAt(reachFor(0, fog.startShare()));
    stepFog(still ? 60 : 0); // At once, so no frame is without its birds.
    if (still) drawEdge();
    document.addEventListener('pointermove', onPointer);
    document.addEventListener('pointerdown', onPointer);
    document.addEventListener('keydown', onKey);
    document.addEventListener('focusin', onFocus);
    label();
  }

  /** Draw a scene for `area`, placed so that the sidebar still frames its own part of it. */
  function fit({ canvas, shore }) {
    const share = area.width / SCENE.width;
    canvas.style.width = `${share * 100}%`;
    canvas.style.aspectRatio = `${area.width} / ${SCENE.height - area.top}`;
    if (container.clientWidth) shore.resize(container.clientWidth * lie.size * share, area);
  }

  /** The scene in its usual place: the same picture as over the page, of which only the sidebar's part shows. */
  function settle(raised) {
    sizeScene();
    area = roomToGrow(raised)?.area || HOME_AREA;
    fit(raised);
    showOwnPart(raised);
  }

  function showOwnPart({ shore }) {
    shore.showWhole(false, SCENE.width / lie.size, topOfView({ width: container.clientWidth, height: container.clientHeight }, lie));
  }

  /** In a low sidebar all of the scene is drawn, only smaller. */
  function sizeScene() {
    if (overPage) return;
    lie = sceneInWindow({ width: container.clientWidth, height: container.clientHeight });
    container.style.setProperty('--shore-size', lie.size);
    container.style.setProperty('--shore-sunk', `${lie.sunk}px`);
  }

  function home() {
    delete container.dataset.extended;
    current.shore.setBirdsApart(false);
    const { size } = lie;
    settle(current);
    current.shore.draw();
    if (still) drawEdge();
    else if (lie.size !== size) pane.animate([{ opacity: 0 }, { opacity: 1 }], FADE_MS); // The sidebar changed under the fog, and the scene is another size.
  }

  function collapse({ now = false, swept = false } = {}) {
    if (!extended && !(now && fog.reach())) return;
    extended = null;
    document.removeEventListener('pointermove', onPointer);
    document.removeEventListener('pointerdown', onPointer);
    document.removeEventListener('keydown', onKey);
    document.removeEventListener('focusin', onFocus);
    label();
    idle.reset();
    if (now || still || !visible) {
      fog.clear();
      home();
    } else fog.recede(swept && pointer);
  }

  function wipe(from, to) {
    fog.wipe(from, to);
    sinceWiped = 0;
  }
  const onPointer = (event) => {
    const near = isNearExtension({ x: event.clientX, y: event.clientY }, extended.home, extended.box, margin);
    if (!event.buttons) armed = true;
    if (!near || !armed) return;
    // A finger cannot sweep without scrolling, and a still picture has no frames to wipe it in.
    if (still || event.pointerType === 'touch') collapse();
    else if (pointer) wipe(pointer, { x: event.clientX, y: event.clientY });
  };
  const onKey = (event) => {
    if (event.key === 'Escape') collapse();
  };
  // Something reached with the keyboard must not stay under the scene.
  const isUnder = (target, box) => {
    if (!target || container.contains(target) || !target.matches(':focus-visible')) return false;
    const { left, right, top, bottom } = target.getBoundingClientRect();
    return left < box.right && right > box.left && top < box.bottom && bottom > box.top;
  };
  const onFocus = ({ target }) => {
    if (isUnder(target, extended.box)) collapse();
  };
  toggle.addEventListener('click', () => (extended ? collapse() : extend()));
  const track = ({ clientX, clientY }) => {
    const to = { x: clientX, y: clientY };
    // Fog on its way back still gives way, or it would slide over a sweep that is not finished.
    if (pointer && !extended && 'extended' in container.dataset) wipe(pointer, to);
    pointer = to;
  };
  // On the window, so that `onPointer` still has the place the pointer came from.
  window.addEventListener('pointermove', track, { passive: true });
  window.addEventListener('pointerdown', track, { passive: true });
  document.documentElement.addEventListener('pointerleave', () => (pointer = null));
  window.addEventListener('blur', timeAway.leave);
  // The boxes were measured in the old window.
  window.addEventListener('resize', () => collapse({ now: true }));

  const resized = new ResizeObserver(() => {
    container.style.setProperty('--shore-round', `${cutRound(container.clientHeight)}px`);
    container.toggleAttribute('data-shut', !overPage && !opensAt(container.clientHeight));
    if (current && !('extended' in container.dataset)) {
      sizeScene();
      showOwnPart(current); // At once, or a place that grows has a bare strip above the sky until the redraw.
    }
    clearTimeout(redraw);
    redraw = setTimeout(() => {
      if (current && container.clientWidth && !('extended' in container.dataset)) {
        settle(current);
        current.shore.draw();
      }
      if ((still || !awake.is()) && current) drawEdge();
    }, REDRAW_AFTER_MS);
  });
  resized.observe(container);
  // What is above and below it can move it without changing its size, and a still picture has no frames to notice.
  if (still) [...container.parentElement.children].forEach((part) => resized.observe(part));
  new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    if (!current) return;
    play();
    if (!visible) {
      collapse({ now: true });
      endOuting();
    }
  }).observe(container);

  /** What is above and below the scene in the sidebar can change and move it. The part over the page goes along. */
  function follow() {
    const home = place();
    const box = areaBox(home, area);
    const moved = Math.abs(box.left - lastBox.left) + Math.abs(box.bottom - lastBox.bottom) > 0.5;
    if (Math.abs(box.right - box.left - (lastBox.right - lastBox.left)) > 0.5) {
      if (!overPage) collapse({ now: true }); // Drawn for a wider sidebar, it would stick out over the page.
      return;
    }
    if (!moved) return;
    lastBox = box;
    if (extended) Object.assign(extended, { home, box });
    fog.moveTo(box);
  }

  /**
   * The longer this part of the page goes unused, the more of the scene shows. With the app out of
   * focus nothing on the page is in use, wherever the pointer and the cursor were left.
   */
  function growUnused(drawn) {
    const away = timeAway.take();
    if (still || (extended ? !extended.byItself : 'extended' in container.dataset)) return;
    const room = extended || roomToGrow();
    if (!room) return;
    const atHome = pointer && isOver(pointer, room.home);
    const near = pointer && isNearExtension(pointer, room.home, room.box, margin);
    const here = near || atHome;
    const used = !away && (isUnder(document.activeElement, room.box) || (here && !extended));
    const grown = idle.step(away || drawn, { used, held: !away && (here || busy()) });
    if (grown === null) collapse();
    else {
      if (!extended) extend({ byItself: true });
      if (extended) fog.stopAt(reachFor(grown, fog.startShare()));
      if (away > UNSEEN_SECONDS) stepFog(away); // It grew where no one saw it, so it is simply there.
    }
  }

  /** Whether something is being done with the scene, which wants every frame. Left alone it has a few. */
  function handled() {
    if (sinceWiped < SWEPT_SECONDS) return true;
    if (extended ? !extended.byItself : 'extended' in container.dataset) return true; // Opened by a press, or going back.
    return Boolean(pointer) && isOver(pointer, place());
  }

  /** The scene moves only while it can be seen and someone can be looking. */
  function play() {
    if (!current) return;
    if (visible && awake.is()) current.shore.start();
    else current.shore.stop();
  }

  // ---------- birds out over the page ----------

  /** Where the picture is on the page now, and how many pixels one of its units takes. */
  function frame() {
    const { left, top, width } = stage.getBoundingClientRect(); // The same at every size: only more shows.
    return { left, top, scale: width / SCENE.width };
  }

  /** The lamp, in the pixels of a box in the window, and the angles its beam goes out between. */
  function lampIn(box) {
    const { left, top, scale } = frame();
    const { x, y } = current.shore.lamp;
    return { x: left + x * scale - box.left, y: top + y * scale - box.top, beam: SCENES[current.name].place.beam };
  }

  /** Whoever looks through a window sees what is far beyond it move as they do, and its rim the other way. */
  function lookThrough(seconds) {
    watched += seconds;
    const { left, right, top, bottom } = container.getBoundingClientRect();
    const off = (at, from, to) => Math.max(-1, Math.min(1, (at - (from + to) / 2) / GAZE.over));
    const to = pointer ? { x: off(pointer.x, left, right), y: off(pointer.y, top, bottom) } : { x: Math.sin((watched / SWAY.seconds) * Math.PI * 2) * SWAY.most, y: 0 };
    const share = 1 - Math.exp(-seconds / GAZE.seconds);
    gaze.x += (to.x - gaze.x) * share;
    gaze.y += (to.y - gaze.y) * share;
    current.shore.lookFrom(gaze.x * GAZE.far, ((gaze.y + 1) / 2) * GAZE.down); // Never up: under the mountains there is nothing but water.
  }

  /** How far the window has grown, and the lamp that lights its rim. */
  function edgeNow() {
    const { top, bottom } = container.getBoundingClientRect();
    const { x, y } = lampIn({ left: 0, top: 0 });
    const grown = 'extended' in container.dataset ? fog.reach() * (lastBox.bottom - lastBox.top) - (bottom + lie.sunk - top) : 0;
    return { raised: Math.max(0, grown), lamp: { x, y }, lean: -gaze.x * GAZE.rim, solidAt: fog.solidAt };
  }
  const drawEdge = () => edge.draw(current.look, container.getBoundingClientRect(), edgeNow());

  /** Moves the fog on, with the birds over it. Returns false once it has all gone back. */
  function stepFog(seconds) {
    return fog.step(seconds, [...stage.children], current.look, (c, reach) => {
      const { left, top, scale } = frame();
      const ratio = c.canvas.width / (lastBox.right - lastBox.left);
      c.setTransform(scale * ratio, 0, 0, scale * ratio, (left - lastBox.left) * ratio, (top - lastBox.top) * ratio);
      current.shore.roam(Math.max(SCENE.width, area.width * reach)); // Where they can be seen.
      current.shore.paintFlock(c, (bird) => birdShows(bird, reach, area));
    }, pointer, lampIn(lastBox));
  }

  /** The birds that can be seen, in window pixels. */
  function birdsNow() {
    if (!current || !visible || sinceWiped < SWEPT_SECONDS) return [];
    const { left, top, scale } = frame();
    const box = extended ? extended.box : container.getBoundingClientRect();
    const seen = current.shore.birds
      .filter((b) => !b.out && b.state !== 'away' && b.state !== 'under' && (!extended || birdShows(b, fog.reach(), area) > 0.5))
      .map((b) => {
        const reach = b.size * BIRD_BODY * sizeAt(b.z) * scale;
        const resting = b.state === 'perch' || b.state === 'float';
        return { species: b.species, x: left + b.x * scale, y: top + b.y * scale - (resting ? reach : 0), reach };
      })
      .filter(({ x, y }) => x > box.left && x < box.right && y > box.top && y < box.bottom);
    const away = outing?.air.place();
    return away ? [...seen, away] : seen;
  }
  const watch = createBirdWatch({ birdsNow, look: () => current.look });
  // A still picture has no frames to follow the pointer in.
  if (still) document.addEventListener('pointermove', () => watch.step(SAVE_LIVES_SECONDS), { passive: true });

  function live(seconds) {
    current.shore.birds.forEach((b) => {
      if (b.state !== 'away') lived[b.species] = (lived[b.species] || 0) + seconds;
    });
    if ((sinceSaved += seconds) < SAVE_LIVES_SECONDS) return;
    document.cookie = livesCookie(addLives(readLives(document.cookie), lived));
    lived = {};
    sinceSaved = 0;
  }
  const secondsFor = (species) => {
    const lives = addLives(readLives(document.cookie), lived);
    return secondsOut(strengthOf(lives[species], points));
  };

  function endOuting(fading = false) {
    if (!outing) return;
    if (fading) outing.air.fade();
    else {
      outing.air.remove();
      if (outing.bird.then === 'home') current.shore.recall(outing.bird);
    }
    outing = null;
  }

  const busy = () => document.querySelector('dialog[open]') || document.activeElement?.matches('textarea, select, input:not([type="checkbox"])');

  function sendOut() {
    if (still || outing || !visible) return false;
    const { left, top, scale } = frame();
    const crop = extended ? 0 : Math.max(0, (container.getBoundingClientRect().top - top) / scale); // A short window hides the top.
    const usual = SCENE.width / lie.size - 28;
    const side = extended && overPage ? Math.max(usual, area.width * 0.65 * fog.reach()) : usual; // Extended, the scene thins out towards its right.
    const page = document.querySelector('main').getBoundingClientRect();
    const way = wayThrough({ left: page.left, width: window.innerWidth, height: window.innerHeight, cards: cardsOnPage(page.left), isOpen }, Math.random);
    const inPicture = ([x, y, z]) => [(x - left) / scale, (y - top) / scale, z];
    const bird = current.shore.sendOut({
      leave: [side, Math.max(48, crop + 22), 0.5],
      points: way.first().map(inPicture),
      more: () => way.more().map(inPicture),
      secondsFor,
      home: [
        [side, Math.max(44, crop + 20), 0.5],
        [side - 54, Math.max(54, crop + 28), 0],
      ],
    });
    if (!bird) return false;
    outing = { bird, air: createPageAir(bird, current.shore.paintBird, frame) };
    return true;
  }

  function onFrame(seconds, raised) {
    if (raised !== current) return;
    sinceWiped += seconds;
    if (!overPage) lookThrough(seconds);
    if ('extended' in container.dataset) {
      follow();
      if ('extended' in container.dataset && !stepFog(seconds)) home();
    }
    if (!overPage || !extended || fog.reach() < 0.5) edge.step(seconds, current.look, container.getBoundingClientRect(), edgeNow(), EDGE_SECONDS[handled() ? 'busy' : 'calm']);
    if (extended && fog.wiped() >= wipeShare) collapse({ swept: true });
    growUnused(seconds);
    live(seconds);
    watch.step(seconds);
    if (outing) {
      if (outing.bird.then === 'home') outing.air.draw();
      else endOuting();
      return;
    }
    if ((untilOuting -= seconds) > 0) return;
    untilOuting = !busy() && sendOut() ? pause() : TRY_AGAIN_SECONDS;
  }

  // ---------- scenes ----------

  function raise(name, look) {
    const canvas = document.createElement('canvas');
    stage.append(canvas);
    const raised = { canvas, name, look };
    raised.shore = createShore(canvas, {
      scene: SCENES[name],
      look,
      seed: Math.floor(Math.random() * 2 ** 31),
      still,
      rate: () => (handled() ? framesPerSecond.busy : framesPerSecond.calm),
      choose: (present) => nextBird(look, present, rareBirdChance),
      onFrame: (seconds) => onFrame(seconds, raised),
    });
    if ('extended' in container.dataset) {
      raised.shore.setBirdsApart(true);
      fit(raised);
    } else settle(raised);
    if (still || !awake.is()) { // No frames are coming, so it is drawn once with its birds about.
      raised.shore.advance(STILL_AFTER_SECONDS);
      raised.shore.draw();
    }
    canvas.addEventListener('click', (event) => {
      const { left, top, scale } = frame();
      const x = (event.clientX - left) / scale;
      const y = (event.clientY - top) / scale;
      if (Math.hypot(x - raised.shore.lamp.x, y - raised.shore.lamp.y) < LAMP_REACH) sendOut();
      else raised.shore.poke(x, y);
    });
    return raised;
  }

  awake.onChange((is) => {
    if (!is) {
      endOuting(true); // A bird would stand still over the page.
      watch.dismiss();
      stage.querySelectorAll('.leaving').forEach((canvas) => canvas.remove());
    }
    play();
  });

  return {
    extend,
    /** Where the lamp of the scene shown is in the window, and its beam's angles; null when no scene shows. */
    lamp() {
      if (!current?.shore.lamp || !stage.getClientRects().length) return null;
      return lampIn({ left: 0, top: 0 });
    },
    earned(next) {
      points = next;
    },
    show(look) {
      const name = sceneAt(Date.now(), sceneMinutes);
      if (current && current.name === name && current.look === look) return;
      const old = current;
      endOuting(true);
      watch.dismiss();
      old?.shore.setBirdsApart(false); // Its birds fade with it.
      current = raise(name, look);
      play();
      if (still && extended) stepFog(60);
      if (still || !awake.is()) drawEdge();
      if (!old) return;
      if (!awake.is()) old.shore.stop();
      old.canvas.classList.add('leaving');
      setTimeout(
        () => {
          old.shore.stop();
          old.canvas.remove();
        },
        still ? 0 : FADE_MS,
      );
    },
  };
}
