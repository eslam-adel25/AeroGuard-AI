export function isCentralPortalAvailable(
  desktopMarker: { isDesktop: true } | undefined,
): boolean;

export type ApplicationMode = "website" | "desktop";

export function getApplicationMode(
  desktopMarker: { isDesktop: true } | undefined,
  configuredMode: string | undefined,
): ApplicationMode;
