import { createContext, useContext } from "react";

/**
 * Where the open session's API is: `/api` for a single session, or `/api/s/<key>` when several are open in tabs
 * (server/setup.py). Everything that asks the server for a session's data builds its URL from this.
 */
export const ApiBase = createContext("/api");
export const useApi = (): string => useContext(ApiBase);
