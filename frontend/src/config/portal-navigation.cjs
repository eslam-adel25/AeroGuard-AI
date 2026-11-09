"use strict";

function isCentralPortalAvailable(desktopMarker) {
  return desktopMarker?.isDesktop !== true;
}

module.exports = { isCentralPortalAvailable };
