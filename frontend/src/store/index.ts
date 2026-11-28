import { configureStore, createListenerMiddleware, isAnyOf } from "@reduxjs/toolkit";
import { writeSession } from "../account/demoProfiles";
import { requestBookingApi } from "../api/preorders";
import authReducer, { profileChanged, restoreSession, type AuthState } from "./authSlice";
import bookingsReducer, { bookingsCleared, type BookingsState } from "./bookingsSlice";

type StoreState = { auth: AuthState; bookings: BookingsState };

export function createAppStore() {
  const listener = createListenerMiddleware<StoreState>();
  listener.startListening({
    matcher: isAnyOf(profileChanged, restoreSession.fulfilled, restoreSession.rejected),
    effect(action, api) {
      if (profileChanged.match(action) && action.payload === null) {
        // API читает прежний токен до того, как мы удалим его из браузера.
        void requestBookingApi("/auth/logout", { method: "POST" }).catch(() => undefined);
      }
      const previous = api.getOriginalState().auth.profile;
      const current = api.getState().auth.profile;
      writeSession(current);
      if (previous?.id !== current?.id) api.dispatch(bookingsCleared());
    },
  });

  return configureStore({
    reducer: { auth: authReducer, bookings: bookingsReducer },
    middleware: (getDefaultMiddleware) => getDefaultMiddleware().prepend(listener.middleware),
    devTools: import.meta.env.DEV,
  });
}

export const store = createAppStore();
export type RootState = ReturnType<typeof store.getState>;
export type AppDispatch = typeof store.dispatch;
