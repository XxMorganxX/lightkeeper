// Electron shell for the Lightkeeper UI (SPEC, The page).
//
// Runs the UI server in this process, opens one locked-down window on its one-time entry link,
// and shows native notifications by following the event stream through the server module (the
// page itself never notifies inside Electron). Pull request links open in the default browser,
// and only if they are https://github.com/ links.
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { app, BrowserWindow, Notification, shell, session } from 'electron';
import { start } from '../server.js';
import { readConfigs } from '../server/owner_settings.js';
import { needsJobLookup, notificationFor, waitingSummary } from '../web/lib/notification_rule.js';
import { attentionNote } from '../web/lib/attention_rule.js';
import { isGithubUrl } from './links.js';
import '../web/zone_places.js';
import '../web/daylight.js';

const ELECTRON_DIR = path.dirname(fileURLToPath(import.meta.url));
const FOCUS_JOB_CHANNEL = 'lightkeeper:focus-job';
const JOB_ID_PATTERN = /^jb_[0-9a-f]{12}$/;
const ATTENTION = 'attention'; // the page a notification with no one job opens

const { ui: config, research: researchSettings } = readConfigs();
let ui = null;
let window = null;
let stopFollowing = null;
// Electron drops a notification's click handler if the object is garbage collected.
const liveNotifications = new Set();

function openExternallyIfGithub(url) {
  if (isGithubUrl(url)) shell.openExternal(url);
}

function createWindow(focusJobId) {
  const w = config.window;
  window = new BrowserWindow({
    width: w.width,
    height: w.height,
    minWidth: w.min_width,
    minHeight: w.min_height,
    // The page follows sunrise and sundown; so does the frame before it loads.
    backgroundColor: globalThis.lightkeeperDaylight.lookAt(new Date()) === 'night' ? w.background_color_night : w.background_color_day,
    title: 'Lightkeeper',
    // macOS: no title bar. The system's own close, minimise and full-screen buttons sit inside
    // the page, which leaves room for them and is dragged by its top edge.
    ...(process.platform === 'darwin' ? { titleBarStyle: 'hiddenInset', trafficLightPosition: { x: w.window_buttons_x, y: w.window_buttons_y } } : {}),
    show: false,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
      preload: path.join(ELECTRON_DIR, 'preload.cjs'),
    },
  });
  window.once('ready-to-show', () => window.show());
  window.on('closed', () => { window = null; });
  // Looking at the window is the acknowledgement: clear the dock badge a refused notification left.
  window.on('focus', () => { if (app.dock) app.dock.setBadge(''); });

  const contents = window.webContents;
  contents.setWindowOpenHandler(({ url }) => {
    openExternallyIfGithub(url);
    return { action: 'deny' };
  });
  contents.on('will-navigate', (event, url) => {
    if (!url.startsWith(`${ui.origin}/`)) {
      event.preventDefault();
      openExternallyIfGithub(url);
    }
  });
  contents.on('will-redirect', (event, url) => {
    if (!url.startsWith(`${ui.origin}/`)) event.preventDefault();
  });

  // A fresh one-time link each time a window opens. Its fragment (the session key, and the job
  // to open) survives the redirect to "/".
  window.loadURL(ui.mintEntryUrl({ jobId: focusJobId && JOB_ID_PATTERN.test(focusJobId) ? focusJobId : undefined }));
}

function focusJob(jobId) {
  if (!window) {
    createWindow(jobId);
    return;
  }
  if (window.isMinimized()) window.restore();
  window.show();
  window.focus();
  if (JOB_ID_PATTERN.test(jobId) || jobId === ATTENTION) window.webContents.send(FOCUS_JOB_CHANNEL, jobId);
}

// A notification that fails must not take the app down, but it must not vanish silently either.
function reportNotifyFailure(err) {
  process.stderr.write(`notification failed: ${err && err.message ? err.message : err}\n`);
}

// macOS refuses notifications from an app the user has not allowed (System Settings,
// Notifications). The dock needs no permission, so something waiting is never silent.
function signalOnDock() {
  if (!app.dock) return;
  app.dock.setBadge('!');
  app.dock.bounce('informational');
  console.log('notification fallback: dock badge set');
}

function showNotification(note) {
  const shown = new Notification({ title: note.title, body: note.body });
  liveNotifications.add(shown);
  shown.on('click', () => {
    focusJob(note.jobId || (note.kind === ATTENTION ? ATTENTION : ''));
    liveNotifications.delete(shown);
  });
  shown.on('close', () => liveNotifications.delete(shown));
  // The 'show' event comes from the OS, so this line is evidence the notification was raised.
  // Only the kind and job id are logged: titles and bodies hold job text.
  shown.on('show', () => console.log(`notification shown: ${note.kind || 'notice'} ${note.jobId || ''}`));
  shown.on('failed', (_event, error) => {
    reportNotifyFailure(error);
    signalOnDock();
  });
  console.log(`notification raised: ${note.kind || 'notice'} ${note.jobId || ''}`);
  shown.show();
}

async function notifyFor(event) {
  if (!needsJobLookup(event) || !Notification.isSupported()) return;
  const job = await ui.getJob(event.job_id);
  const note = notificationFor(event, job, config.notifications);
  if (note) showNotification(note);
}

// Stalls, machines that are off and ended sign-ins make no event, so the list is read again and again.
let attentionSeen = null;
async function notifyAttention() {
  const items = await ui.attention();
  if (!items) return; // not answered: nothing is forgotten, and the next look asks again
  const { seen, note } = attentionNote(items, attentionSeen);
  attentionSeen = seen;
  if (note && Notification.isSupported()) showNotification(note);
}

// The follower starts after the newest event, so work that came to wait while the app was
// closed would go unannounced. One summary covers it.
async function notifyWaitingAtStart() {
  if (!Notification.isSupported()) return;
  const note = waitingSummary(await ui.listJobs(['held', 'in_review', 'pr_open', 'reported']), config.notifications);
  if (note) showNotification(note);
}

function lockDownSessions() {
  const ses = session.defaultSession;
  // The page needs no camera, microphone, geolocation or web notifications.
  ses.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
  ses.setPermissionCheckHandler(() => false);
  app.on('web-contents-created', (_event, contents) => {
    contents.on('will-attach-webview', (event) => event.preventDefault());
  });
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.setName('Lightkeeper');
  app.on('second-instance', () => (window ? focusJob('') : createWindow()));

  app.whenReady().then(async () => {
    lockDownSessions();
    ui = await start({ config, researchSettings, port: config.electron_ui_port });
    stopFollowing = ui.followEvents((event) => {
      notifyFor(event).catch(reportNotifyFailure);
    });
    notifyWaitingAtStart().catch(reportNotifyFailure);
    notifyAttention().catch(reportNotifyFailure);
    setInterval(() => notifyAttention().catch(reportNotifyFailure), config.page.attention_refresh_seconds * 1000);
    createWindow();
    app.on('activate', () => {
      if (!window) createWindow();
    });
  }).catch((err) => {
    process.stderr.write(`Lightkeeper UI could not start: ${err.message}\n`);
    app.exit(1);
  });

  // On macOS the app (and its notifications) stays alive with no window, as Mac apps do.
  app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') app.quit();
  });

  app.on('before-quit', () => {
    if (stopFollowing) stopFollowing();
    if (ui) ui.close();
  });
}
