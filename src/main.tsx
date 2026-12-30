import React from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { PLAYLISTS_KEY } from "./playlists";
import { PREFERENCES } from "./preferences";
import { adoptStorageFromBeforeRename } from "./renamedStorage";
import "./styles.css";

try {
  adoptStorageFromBeforeRename(localStorage, [
    PLAYLISTS_KEY,
    ...Object.values(PREFERENCES),
  ]);
} catch (error) {
  console.error("Settings from before the rename were not adopted", error);
}

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
