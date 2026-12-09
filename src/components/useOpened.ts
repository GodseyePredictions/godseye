"use client";

import { useSyncExternalStore } from "react";

/* The time the page was opened, read once. The server's copy of the page has no clock (0), so there only an engine's
   own flag says a game has started; the reader's browser then marks every game whose start has passed
   (`hasStarted` in src/lib/started.ts). The soccer page keeps its own copy of this clock (src/components/SoccerApp.tsx). */
let opened: number | null = null;
const readOpened = () => (opened ??= Date.now());
const never = () => () => {};

export const useOpened = (): number => useSyncExternalStore(never, readOpened, () => 0);
