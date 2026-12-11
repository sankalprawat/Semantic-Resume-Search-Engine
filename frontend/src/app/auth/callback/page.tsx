"use client";

import React, { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { AlertCircle } from "lucide-react";
import { getSupabaseClient } from "@/lib/supabase";
import { LoadingSplash } from "@/components/ui/LoadingSplash";
import { BrandLogo } from "@/components/ui/BrandLogo";
import { Button } from "@/components/ui/Button";

export default function AuthCallbackPage() {
  const router = useRouter();
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    const supabase = getSupabaseClient();
    if (!supabase) {
      setErrorMsg("Supabase authentication is not configured in this environment.");
      return;
    }

    let isMounted = true;
    const params = new URLSearchParams(window.location.search);
    const urlError = params.get("error_description") || params.get("error");
    const code = params.get("code");

    if (urlError) {
      setErrorMsg(urlError);
      return;
    }

    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((event, session) => {
      if (!isMounted) return;
      if (event === "SIGNED_IN" && session) {
        router.replace("/");
      }
    });

    const finalizeSignIn = async () => {
      const { data: existing } = await supabase.auth.getSession();
      if (!isMounted) return;

      if (existing.session) {
        router.replace("/");
        return;
      }

      if (code) {
        const { error } = await supabase.auth.exchangeCodeForSession(code);
        if (!isMounted) return;

        if (!error) {
          router.replace("/");
          return;
        }

        const { data: fallback } = await supabase.auth.getSession();
        if (!isMounted) return;

        if (fallback.session) {
          router.replace("/");
          return;
        }

        setErrorMsg(error.message || "Unable to complete Google sign-in.");
        return;
      }

      router.replace("/");
    };

    void finalizeSignIn();

    return () => {
      isMounted = false;
      subscription.unsubscribe();
    };
  }, [router]);

  if (errorMsg) {
    return (
      <main className="min-h-dvh flex items-center justify-center bg-surface-50 dark:bg-[#121110] px-4 py-8 text-ink-primary dark:text-[#F5F4F0]">
        <div className="w-full max-w-md rounded-2xl border border-[#E6E4DD] dark:border-white/10 bg-white dark:bg-[#1E1C1A] p-6 sm:p-8 shadow-sm text-center space-y-4">
          <div className="w-12 h-12 rounded-2xl bg-surface-100 dark:bg-white/[0.06] border border-[#E6E4DD] dark:border-white/10 mx-auto flex items-center justify-center p-1.5">
            <BrandLogo className="w-full h-full" />
          </div>
          <div className="inline-flex items-center gap-2 text-xs font-medium text-red-700 dark:text-red-300 bg-red-50 dark:bg-red-950/40 border border-red-200 dark:border-red-900/60 px-3 py-2 rounded-xl">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{errorMsg}</span>
          </div>
          <div>
            <Button
              variant="primary"
              size="md"
              className="w-full"
              onClick={() => router.replace("/")}
            >
              Return to Sign In
            </Button>
          </div>
        </div>
      </main>
    );
  }

  return <LoadingSplash isVisible={true} />;
}
