"use client";

import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import type { Session, User } from "@supabase/supabase-js";
import { getSupabaseClient, isSupabaseConfigured } from "@/lib/supabase";

interface AuthContextType {
  session: Session | null;
  user: User | null;
  accessToken: string | null;
  isAuthLoading: boolean;
  isConfigured: boolean;
  accessDeniedMessage: string | null;
  setAccessDeniedMessage: (msg: string | null) => void;
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [isAuthLoading, setIsAuthLoading] = useState<boolean>(isSupabaseConfigured);
  const [accessDeniedMessage, setAccessDeniedMessage] = useState<string | null>(null);
  const prevUserIdRef = useRef<string | null>(null);

  useEffect(() => {
    const nextUserId = session?.user?.id ?? null;
    if (!nextUserId || (prevUserIdRef.current && prevUserIdRef.current !== nextUserId)) {
      setAccessDeniedMessage(null);
    }
    prevUserIdRef.current = nextUserId;
  }, [session]);

  useEffect(() => {
    const handleForbidden = (event: Event) => {
      const customEvent = event as CustomEvent<string>;
      setAccessDeniedMessage(
        customEvent.detail || "Your account is not authorized to access this workspace."
      );
    };

    window.addEventListener("semanticpin:forbidden", handleForbidden);
    return () => {
      window.removeEventListener("semanticpin:forbidden", handleForbidden);
    };
  }, []);

  useEffect(() => {
    const supabase = getSupabaseClient();
    if (!supabase) {
      setIsAuthLoading(false);
      return;
    }

    let isMounted = true;

    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((_event, nextSession) => {
      if (!isMounted) return;
      setSession(nextSession);
      setIsAuthLoading(false);
    });

    supabase.auth
      .getSession()
      .then(({ data }) => {
        if (!isMounted) return;
        setSession(data.session ?? null);
      })
      .catch(() => {
        if (!isMounted) return;
        setSession(null);
      })
      .finally(() => {
        if (isMounted) {
          setIsAuthLoading(false);
        }
      });

    return () => {
      isMounted = false;
      subscription.unsubscribe();
    };
  }, []);

  const signOut = useCallback(async () => {
    const supabase = getSupabaseClient();
    if (supabase) {
      await supabase.auth.signOut();
    }
    setSession(null);
    setAccessDeniedMessage(null);
  }, []);

  const value = useMemo<AuthContextType>(
    () => ({
      session,
      user: session?.user ?? null,
      accessToken: session?.access_token ?? null,
      isAuthLoading,
      isConfigured: isSupabaseConfigured,
      accessDeniedMessage,
      setAccessDeniedMessage,
      signOut,
    }),
    [session, isAuthLoading, accessDeniedMessage, signOut]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return ctx;
}
