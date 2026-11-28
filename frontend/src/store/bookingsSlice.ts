import { createAsyncThunk, createSlice, type PayloadAction } from "@reduxjs/toolkit";
import { getMyPreorders, type Preorder } from "../api/preorders";
import type { AppDispatch, RootState } from "./index";
import type { AuthState } from "./authSlice";

export type BookingsState = {
  ownerId: number | null;
  items: Preorder[];
  status: "idle" | "loading" | "succeeded" | "failed";
  error: string | null;
  requestId?: string;
};

function initialState(): BookingsState {
  return { ownerId: null, items: [], status: "idle", error: null };
}

export const fetchBookings = createAsyncThunk<
  Preorder[], number,
  { state: { auth: AuthState; bookings: BookingsState }; rejectValue: string }
>("bookings/fetchBookings", async (userId, { signal, rejectWithValue }) => {
  try {
    return await getMyPreorders(userId, signal);
  } catch (cause) {
    return rejectWithValue(cause instanceof Error ? cause.message : "Не удалось загрузить заказы с сервера.");
  }
}, {
  condition: (userId, { getState }) => {
    const state = getState();
    return state.auth.profile?.id === userId &&
      !(state.bookings.ownerId === userId && state.bookings.status === "loading");
  },
});

const bookingsSlice = createSlice({
  name: "bookings",
  initialState,
  reducers: {
    bookingsCleared: initialState,
    bookingUpdated(state, action: PayloadAction<Preorder>) {
      const order = action.payload;
      if (state.ownerId !== null && state.ownerId !== order.user_id) return;
      state.ownerId = order.user_id;
      const index = state.items.findIndex((item) => item.id === order.id);
      if (index >= 0) state.items[index] = order;
      else state.items.unshift(order);
      // Запоздавший ответ загрузки не должен отменять результат оплаты или отмены.
      state.requestId = undefined;
      state.status = "succeeded";
      state.error = null;
    },
  },
  extraReducers(builder) {
    builder
      .addCase(fetchBookings.pending, (state, action) => {
        if (state.ownerId !== action.meta.arg) state.items = [];
        state.ownerId = action.meta.arg;
        state.status = "loading";
        state.requestId = action.meta.requestId;
        state.error = null;
      })
      .addCase(fetchBookings.fulfilled, (state, action) => {
        if (state.requestId !== action.meta.requestId || state.ownerId !== action.meta.arg) return;
        state.items = action.payload;
        state.status = "succeeded";
        state.requestId = undefined;
      })
      .addCase(fetchBookings.rejected, (state, action) => {
        if (state.requestId !== action.meta.requestId || state.ownerId !== action.meta.arg) return;
        state.status = action.meta.aborted ? "idle" : "failed";
        state.error = action.meta.aborted ? null : action.payload ?? "Не удалось загрузить заказы.";
        state.requestId = undefined;
      });
  },
});

export const { bookingsCleared } = bookingsSlice.actions;

export function updateBooking(order: Preorder) {
  return (dispatch: AppDispatch, getState: () => RootState) => {
    if (getState().auth.profile?.id === order.user_id) {
      dispatch(bookingsSlice.actions.bookingUpdated(order));
    }
  };
}
export const selectBookings = (state: { bookings: BookingsState }) => state.bookings;
export default bookingsSlice.reducer;
