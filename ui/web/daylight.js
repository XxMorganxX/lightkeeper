// Day or night by the sun. Works out how high the sun stands over the city the reader's
// time zone is named for, so no location is asked for and nothing leaves the machine.
//
// A classic script, so theme_boot.js can use it before the first paint. The page's modules, the
// Electron shell and the tests use the same one function, `globalThis.lightkeeperDaylight`.
(function () {
  var RADIANS = Math.PI / 180;
  // The sun's upper edge meets the horizon, bent by the air: the usual meaning of sunrise and sundown.
  var HORIZON_DEGREES = -0.833;
  var UNIX_EPOCH_IN_DAYS_FROM_2000 = -10957.5;
  // With no zone we know, from seven to seven by the reader's own clock.
  var FALLBACK_DAY_HOURS = [7, 19];

  function placeOf(zone) {
    var slash = String(zone).indexOf('/');
    var region = (globalThis.lightkeeperZonePlaces || {})[String(zone).slice(0, slash)] || [];
    var name = String(zone).slice(slash + 1) + ' ';
    var found = region.find(function (entry) { return entry.startsWith(name); });
    if (!found) return null;
    var parts = found.split(' ');
    return { latitude: Number(parts[1]), longitude: Number(parts[2]) };
  }

  /** Degrees above the horizon, good to a fraction of one (the Astronomical Almanac's short form). */
  function sunHeight(date, place) {
    var days = date.getTime() / 86400000 + UNIX_EPOCH_IN_DAYS_FROM_2000;
    var anomaly = (357.529 + 0.98560028 * days) * RADIANS;
    var longitude = (280.459 + 0.98564736 * days + 1.915 * Math.sin(anomaly) + 0.02 * Math.sin(2 * anomaly)) * RADIANS;
    var tilt = 23.439 * RADIANS;
    var ascension = Math.atan2(Math.cos(tilt) * Math.sin(longitude), Math.cos(longitude));
    var declination = Math.asin(Math.sin(tilt) * Math.sin(longitude));
    var siderealDegrees = (18.697374558 + 24.06570982441908 * days) * 15;
    var hourAngle = (siderealDegrees + place.longitude) * RADIANS - ascension;
    var latitude = place.latitude * RADIANS;
    return Math.asin(Math.sin(latitude) * Math.sin(declination) + Math.cos(latitude) * Math.cos(declination) * Math.cos(hourAngle)) / RADIANS;
  }

  function currentZone() {
    try {
      return Intl.DateTimeFormat().resolvedOptions().timeZone || '';
    } catch (err) {
      return '';
    }
  }

  globalThis.lightkeeperDaylight = {
    /** 'day' while the sun is up where the time zone is, otherwise 'night'. */
    lookAt: function (date, zone) {
      var place = placeOf(zone === undefined ? currentZone() : zone);
      if (place) return sunHeight(date, place) > HORIZON_DEGREES ? 'day' : 'night';
      return date.getHours() >= FALLBACK_DAY_HOURS[0] && date.getHours() < FALLBACK_DAY_HOURS[1] ? 'day' : 'night';
    },
  };
})();
