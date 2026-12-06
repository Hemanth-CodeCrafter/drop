export function workspaceStorageKey(actor: string, pilot: boolean) {
 const deployment = [import.meta.env.VITE_API_URL, import.meta.env.VITE_SUPABASE_URL];
 return 'drop.workspace.v1.' + JSON.stringify([pilot ? 'pilot' : 'auth', ...deployment, actor]);
}

export function readWorkspaceStorage(key: string): Record<string, unknown> {
 try {
  const value: unknown = JSON.parse(localStorage.getItem(key) ?? 'null');
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {};
 } catch {
  return {};
 }
}

export function saveWorkspaceStorage(key: string, value: object) {
 try {
  localStorage.setItem(key, JSON.stringify(value));
 } catch {
  // Workspace remains usable when browser storage is unavailable.
 }
}

export function storedText(value: unknown) {
 return typeof value === 'string' ? value.slice(0, 12000) : '';
}

export function storedId(value: unknown) {
 const id = storedText(value);
 return /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(id) ? id : '';
}

export function forgetWorkspaceDrafts(key: string) {
 try {
  const prefix = key + '.draft.';
  for (let index = localStorage.length - 1; index >= 0; index--) {
   const entry = localStorage.key(index);
   if (entry?.startsWith(prefix)) localStorage.removeItem(entry);
  }
  return true;
 } catch {
  return false;
 }
}

export function clearStoredConfirmation(key: string, requestId: string) {
 try {
  if (readWorkspaceStorage(key).key === requestId) localStorage.removeItem(key);
 } catch {
  // The in-memory confirmation still clears when storage is unavailable.
 }
}
