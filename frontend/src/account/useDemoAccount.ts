import { useCallback } from "react";
import type { DemoProfile } from "./demoProfiles";
import { useAppDispatch, useAppSelector } from "../store/hooks";
import { profileChanged, selectProfile } from "../store/authSlice";

export function useDemoAccount() {
  const dispatch = useAppDispatch();
  const profile = useAppSelector(selectProfile);
  const setProfile = useCallback((next: DemoProfile | null) => {
    dispatch(profileChanged(next));
  }, [dispatch]);

  return { profile, setProfile };
}
