export function isCentralPortalAvailable(desktopMarker) {
  return desktopMarker?.isDesktop !== true;
}

export function getApplicationMode(desktopMarker, configuredMode) {
  return desktopMarker?.isDesktop === true || configuredMode === "desktop"
    ? "desktop"
    : "website";
}
