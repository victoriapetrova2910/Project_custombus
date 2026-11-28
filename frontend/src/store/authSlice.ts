import { createAsyncThunk, createSlice, type PayloadAction } from "@reduxjs/toolkit";
import { readSession, readToken, type DemoProfile } from "../account/demoProfiles";
import { BookingApiError, requestBookingApi } from "../api/preorders";

export type AuthState = {
  profile: DemoProfile | null;
  status: "idle" | "checking" | "authenticated" | "anonymous";
  requestId?: string;
  error: string | null;
};

function initialState(): AuthState {
  const profile = readSession();
  return { profile, status: profile ? "idle" : "anonymous", error: null };
}

export const restoreSession = createAsyncThunk<
  DemoProfile, void,
  { state: { auth: AuthState }; rejectValue: { unauthorized: boolean; message: string } }
>("auth/restoreSession", async (_, { signal, rejectWithValue }) => {
  try {
    return await requestBookingApi<DemoProfile>("/auth/me", { signal });
  } catch (cause) {
    return rejectWithValue({
      unauthorized: cause instanceof BookingApiError && [401, 403].includes(cause.status),
      message: cause instanceof Error ? cause.message : "Не удалось проверить аккаунт.",
    });
  }
}, {
  condition: (_, { getState }) => Boolean(readToken()) && getState().auth.status !== "checking",
});

const authSlice = createSlice({
  name: "auth",
  initialState,
  reducers: {
    profileChanged(state, action: PayloadAction<DemoProfile | null>) {
      state.profile = action.payload;
      state.status = action.payload ? "authenticated" : "anonymous";
      state.requestId = undefined;
      state.error = null;
    },
  },
  extraReducers(builder) {
    builder
      .addCase(restoreSession.pending, (state, action) => {
        state.status = "checking";
        state.requestId = action.meta.requestId;
        state.error = null;
      })
      .addCase(restoreSession.fulfilled, (state, action) => {
        if (state.requestId !== action.meta.requestId) return;
        state.profile = action.payload;
        state.status = "authenticated";
        state.requestId = undefined;
      })
      .addCase(restoreSession.rejected, (state, action) => {
        if (state.requestId !== action.meta.requestId) return;
        if (action.payload?.unauthorized) state.profile = null;
        state.status = state.profile ? "authenticated" : "anonymous";
        state.requestId = undefined;
        state.error = action.meta.aborted ? null : action.payload?.message ?? "Не удалось проверить аккаунт.";
      });
  },
});

export const { profileChanged } = authSlice.actions;
export const selectProfile = (state: { auth: AuthState }) => state.auth.profile;
export default authSlice.reducer;
