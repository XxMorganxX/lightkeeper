// Runs before the first paint, so the page never flashes the wrong look. It is a classic script
// on purpose: modules are deferred. The rule is in daylight.js, loaded just before this.
(function () {
  document.documentElement.setAttribute('data-theme', window.lightkeeperDaylight.lookAt(new Date()));
  // In the app on macOS the window has no title bar: the page leaves room for the
  // window's buttons from the first paint.
  if (window.lightkeeperShell && window.lightkeeperShell.titleBar === 'inset') document.documentElement.setAttribute('data-shell', 'inset');
})();
