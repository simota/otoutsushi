const OLD_PREFIX = "audio2tab.";
const NEW_PREFIX = "otoutsushi.";
const OLD_DATA_FOLDER = "/com.audio2tab.studio/";
const NEW_DATA_FOLDER = "/com.otoutsushi.studio/";

export function adoptStorageFromBeforeRename(
  storage: Pick<Storage, "getItem" | "setItem" | "removeItem">,
  names: readonly string[],
) {
  for (const name of names) {
    const oldKey = name.replace(NEW_PREFIX, OLD_PREFIX);
    const value = storage.getItem(oldKey);
    if (value === null) continue;
    if (storage.getItem(name) === null)
      storage.setItem(name, value.split(OLD_DATA_FOLDER).join(NEW_DATA_FOLDER));
    storage.removeItem(oldKey);
  }
}
