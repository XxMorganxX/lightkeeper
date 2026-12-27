// Which links leave the app. Only pull request pages on github.com open, and they open in the
// default browser, never inside the app's window.

export function isGithubUrl(value) {
  try {
    const url = new URL(value);
    return url.protocol === 'https:' && url.hostname === 'github.com' && url.port === '' && !url.username && !url.password;
  } catch {
    return false;
  }
}
