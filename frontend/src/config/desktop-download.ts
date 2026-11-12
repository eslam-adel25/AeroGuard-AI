export type WindowsInstallerConfiguration =
  | { status: "unconfigured" }
  | { status: "invalid" }
  | { status: "available"; url: string; version?: string };

export function getWindowsInstallerConfiguration(
  configuredUrl: string | undefined,
  configuredVersion?: string,
): WindowsInstallerConfiguration {
  const value = configuredUrl?.trim();
  if (!value) return { status: "unconfigured" };

  try {
    const url = new URL(value);
    if (
      url.protocol !== "https:" ||
      url.username ||
      url.password ||
      !url.pathname.toLowerCase().endsWith(".exe")
    ) {
      return { status: "invalid" };
    }
    const version = configuredVersion?.trim();
    return {
      status: "available",
      url: value,
      ...(version && /^[0-9A-Za-z][0-9A-Za-z.+-]*$/.test(version)
        ? { version }
        : {}),
    };
  } catch {
    return { status: "invalid" };
  }
}
