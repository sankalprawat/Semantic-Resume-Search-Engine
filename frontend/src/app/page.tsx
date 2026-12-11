"use client";

import React from "react";
import dynamic from "next/dynamic";
import { ShieldAlert } from "lucide-react";
import { AuthProvider, useAuth } from "@/context/AuthContext";
import { EngineProvider, usePoolData } from "@/context/EngineContext";
import { AuthScreen } from "@/components/auth/AuthScreen";
import { Header } from "@/components/layout/Header";
import { SplitPane } from "@/components/layout/SplitPane";
import { BrandLogo } from "@/components/ui/BrandLogo";
import { Button } from "@/components/ui/Button";
import { LoadingSplash } from "@/components/ui/LoadingSplash";

const CreatePoolModal = dynamic(
  () =>
    import("@/components/pool/CreatePoolModal").then((m) => m.CreatePoolModal),
  { ssr: false }
);

const ResumeDropzoneModal = dynamic(
  () =>
    import("@/components/upload/ResumeDropzoneModal").then(
      (m) => m.ResumeDropzoneModal
    ),
  { ssr: false }
);

function AppWorkbench() {
  const { isInitialLoading } = usePoolData();

  return (
    <>
      <LoadingSplash isVisible={isInitialLoading} />
      <div className="flex flex-col min-h-dvh md:h-screen overflow-x-hidden md:overflow-hidden bg-surface-50 dark:bg-[#121110] font-sans antialiased text-ink-primary dark:text-[#F5F4F0] transition-colors duration-200">
        <div className="flex flex-col h-full w-full max-w-7xl mx-auto px-2.5 py-2 sm:px-4 sm:py-2.5 gap-2.5 flex-1 min-h-0">
          <Header />
          <SplitPane />
        </div>
        <CreatePoolModal />
        <ResumeDropzoneModal />
      </div>
    </>
  );
}

function AuthGate() {
  const { session, user, isAuthLoading, accessDeniedMessage, signOut } = useAuth();

  if (isAuthLoading) {
    return <LoadingSplash isVisible={true} />;
  }

  if (!session) {
    return <AuthScreen />;
  }

  if (accessDeniedMessage) {
    return (
      <main className="min-h-dvh flex items-center justify-center bg-surface-50 dark:bg-[#121110] px-4 py-8 text-ink-primary dark:text-[#F5F4F0]">
        <div className="w-full max-w-md rounded-2xl border border-[#E6E4DD] dark:border-white/10 bg-white dark:bg-[#1E1C1A] p-6 sm:p-8 shadow-sm text-center space-y-4">
          <div className="w-12 h-12 rounded-2xl bg-surface-100 dark:bg-white/[0.06] border border-[#E6E4DD] dark:border-white/10 mx-auto flex items-center justify-center p-1.5">
            <BrandLogo className="w-full h-full" />
          </div>
          <div className="space-y-1.5">
            <div className="inline-flex items-center gap-1.5 text-xs font-semibold text-amber-800 dark:text-amber-300 bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800/60 px-3 py-1 rounded-full">
              <ShieldAlert className="w-3.5 h-3.5" />
              <span>Access Restricted</span>
            </div>
            <p className="text-xs text-stone-600 dark:text-stone-300 leading-relaxed pt-1">
              {accessDeniedMessage}
            </p>
            {user?.email && (
              <p className="text-[11px] text-stone-500 dark:text-stone-400">
                Signed in as <span className="font-medium">{user.email}</span>
              </p>
            )}
          </div>
          <Button
            type="button"
            variant="primary"
            size="md"
            className="w-full"
            onClick={() => void signOut()}
          >
            Sign Out
          </Button>
        </div>
      </main>
    );
  }

  return (
    <EngineProvider key={user?.id}>
      <AppWorkbench />
    </EngineProvider>
  );
}

export default function Home() {
  return (
    <AuthProvider>
      <AuthGate />
    </AuthProvider>
  );
}
