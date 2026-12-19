export const APP_VERSION = "2.3.1";

export function isNewerVersion(remote: string, local: string): boolean {
  const remoteParts = remote.split(".").map((part) => Number(part));
  const localParts = local.split(".").map((part) => Number(part));
  const length = Math.max(remoteParts.length, localParts.length);
  for (let index = 0; index < length; index += 1) {
    const remotePart = remoteParts[index] || 0;
    const localPart = localParts[index] || 0;
    if (remotePart > localPart) return true;
    if (remotePart < localPart) return false;
  }
  return false;
}
