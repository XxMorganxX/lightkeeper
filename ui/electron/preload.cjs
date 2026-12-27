// Preload for the sandboxed window. It exposes only two flags (so the page knows not to show web
// notifications, and whether to leave room for the window's buttons) and a way to be told which job to focus
// when a notification is clicked. No Node, no Electron APIs, no keys reach the page.
const { contextBridge, ipcRenderer } = require('electron');

const JOB_ID_PATTERN = /^jb_[0-9a-f]{12}$/;

contextBridge.exposeInMainWorld('lightkeeperShell', {
  isElectron: true,
  // 'inset': the window has no title bar and its buttons sit over the page's top left corner.
  titleBar: process.platform === 'darwin' ? 'inset' : 'native',
  onFocusJob(callback) {
    if (typeof callback !== 'function') return;
    ipcRenderer.on('lightkeeper:focus-job', (_event, jobId) => {
      if (typeof jobId === 'string' && (JOB_ID_PATTERN.test(jobId) || jobId === 'attention')) callback(jobId);
    });
  },
});
