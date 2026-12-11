"use client";

import React, { useEffect, useRef, useState } from "react";
import { useAuth } from "@/context/AuthContext";
import { usePoolData, useWorkspaceUi } from "@/context/EngineContext";
import { useTheme } from "@/context/ThemeContext";
import { fetchHealth } from "@/lib/api";
import { PoolDropdown } from "@/components/pool/PoolDropdown";
import { Button } from "@/components/ui/Button";
import { Badge } from "@/components/ui/Badge";
import { BrandLogo } from "@/components/ui/BrandLogo";
import {
  FolderPlus,
  Info,
  LogOut,
  Moon,
  Plus,
  Sparkles,
  Sun,
  User,
  Users,
} from "lucide-react";

interface ModelInfo {
  completion_model: string;
  embedding_model: string;
}

const DEFAULT_MODEL_INFO: ModelInfo = {
  completion_model: "gemini-3.5-flash-lite",
  embedding_model: "gemini-embedding-2",
};

export function Header() {
  const { user, signOut } = useAuth();
  const { activePool, candidates } = usePoolData();
  const { setIsUploadModalOpen, setIsCreatePoolOpen } = useWorkspaceUi();
  const { theme, toggleTheme } = useTheme();

  const [modelInfo, setModelInfo] = useState<ModelInfo>(DEFAULT_MODEL_INFO);
  const [showTooltip, setShowTooltip] = useState(false);
  const [isSigningOut, setIsSigningOut] = useState(false);
  const tooltipContainerRef = useRef<HTMLDivElement>(null);

  const handleSignOut = async () => {
    if (isSigningOut) return;
    setIsSigningOut(true);
    try {
      await signOut();
    } finally {
      setIsSigningOut(false);
    }
  };

  const userEmail = user?.email ?? "";
  const userInitial = userEmail ? userEmail.charAt(0).toUpperCase() : "";

  useEffect(() => {
    let isMounted = true;
    fetchHealth()
      .then((data) => {
        if (isMounted && data?.completion_model) {
          setModelInfo({
            completion_model: data.completion_model,
            embedding_model: data.embedding_model,
          });
        }
      })
      .catch(() => {
        // Retain configured defaults
      });

    return () => {
      isMounted = false;
    };
  }, []);

  // Dismiss info popover on outside click/tap or Escape (for touch devices)
  useEffect(() => {
    if (!showTooltip) return;

    const handlePointerDown = (e: PointerEvent) => {
      if (
        tooltipContainerRef.current &&
        !tooltipContainerRef.current.contains(e.target as Node)
      ) {
        setShowTooltip(false);
      }
    };

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setShowTooltip(false);
    };

    document.addEventListener("pointerdown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("pointerdown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [showTooltip]);

  const effectiveCandidateCount =
    candidates.length > 0 ? candidates.length : (activePool?.candidate_count ?? 0);
  const needsPool = !activePool;
  const needsCandidates = Boolean(activePool) && effectiveCandidateCount === 0;

  const IndexedBadge = ({ compact = false }: { compact?: boolean }) => (
    <Badge
      size={compact ? "sm" : "md"}
      className={compact ? "h-7 min-h-[28px] px-2.5 py-0 inline-flex items-center gap-1.5 text-[11px]" : ""}
      icon={
        <Users
          className={`${
            compact ? "w-3 h-3" : "w-3.5 h-3.5"
          } text-stone-500 dark:text-stone-400`}
        />
      }
      title="Total resumes indexed in active pool"
    >
      <span className="font-semibold text-stone-900 dark:text-stone-100 tabular-nums">
        {effectiveCandidateCount}
      </span>
      <span
        className={`${
          compact ? "text-[10px]" : "text-[11px]"
        } text-stone-500 dark:text-stone-400`}
      >
        Indexed
      </span>
    </Badge>
  );

  const UploadButton = ({ mobile = false }: { mobile?: boolean }) => (
    <Button
      variant={needsCandidates ? "primary" : "secondary"}
      size={mobile ? "sm" : "md"}
      className={mobile ? "h-7 min-h-[28px] px-2.5 py-0 text-[11px] font-medium inline-flex items-center gap-1" : ""}
      onClick={() => setIsUploadModalOpen(true)}
      disabled={!activePool}
      icon={
        <Plus
          className={`w-3 h-3 ${
            needsCandidates ? "text-amber-400 dark:text-stone-950" : "text-current"
          }`}
        />
      }
      title={
        activePool
          ? "Upload candidate PDF resumes"
          : "Select or create a talent pool first"
      }
    >
      <span>{mobile ? "Upload" : "Upload PDFs"}</span>
    </Button>
  );

  const ThemeToggleButton = ({ mobile = false }: { mobile?: boolean }) => (
    <button
      type="button"
      onClick={toggleTheme}
      title={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
      aria-label="Toggle color theme"
      className={`rounded-full text-stone-600 dark:text-stone-300 hover:text-stone-900 dark:hover:text-white bg-[#F7F6F2] dark:bg-[#262422] hover:bg-stone-200/70 dark:hover:bg-stone-700/60 border border-[#E6E4DD] dark:border-[#38342F] transition-all cursor-pointer inline-flex items-center justify-center shrink-0 ${
        mobile ? "p-1.5 min-h-[36px] min-w-[36px]" : "p-1.5"
      }`}
    >
      {theme === "dark" ? (
        <Sun
          className={`${mobile ? "w-3.5 h-3.5" : "w-3.5 h-3.5"} text-amber-400`}
        />
      ) : (
        <Moon
          className={`${mobile ? "w-3.5 h-3.5" : "w-3.5 h-3.5"} text-stone-600`}
        />
      )}
    </button>
  );

  return (
    /* Keep backdrop-filter on ::before so <header> never creates a Backdrop Root for child popovers/dropdowns */
    <header className="relative w-full rounded-2xl md:rounded-full h-auto md:h-[52px] p-2.5 md:px-5 border border-[#E6E4DD] dark:border-white/10 shadow-[0_1px_3px_rgba(0,0,0,0.04)] dark:shadow-[0_4px_24px_rgba(0,0,0,0.4),inset_0_1px_1px_rgba(255,255,255,0.12)] flex flex-col md:flex-row md:items-center justify-between gap-2.5 md:gap-3 shrink-0 z-20 transition-colors duration-200 before:content-[''] before:absolute before:inset-0 before:-z-10 before:rounded-[inherit] before:bg-white dark:before:bg-[#1E1C1A]/75 dark:before:backdrop-blur-xl before:pointer-events-none">
      {/* Row 1 (Mobile) / Left (Desktop): Brand Logo, Info Popover & Mobile Quick Actions */}
      <div className="flex items-center justify-between w-full md:w-auto gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <div
            className="w-7 h-7 rounded-full bg-surface-200/60 dark:bg-white/[0.06] border border-stone-200/70 dark:border-white/10 flex items-center justify-center shrink-0 shadow-2xs overflow-hidden p-0.5"
            title="SemanticPin"
          >
            <BrandLogo className="w-full h-full" />
          </div>

          <div className="flex items-center gap-1.5 min-w-0">
            <h1 className="text-xs font-semibold text-stone-900 dark:text-stone-100 tracking-tight leading-none whitespace-nowrap">
              SemanticPin
            </h1>

            {/* Model Architecture Popover */}
            <div
              ref={tooltipContainerRef}
              className="relative inline-flex items-center"
              onMouseEnter={() => setShowTooltip(true)}
              onMouseLeave={() => setShowTooltip(false)}
            >
              <button
                type="button"
                onClick={() => setShowTooltip((prev) => !prev)}
                aria-expanded={showTooltip}
                aria-label="AI Model Information"
                className="text-stone-400 hover:text-stone-800 dark:hover:text-stone-100 transition-colors cursor-pointer inline-flex items-center justify-center w-6 h-6 rounded-full hover:bg-stone-100 dark:hover:bg-stone-800"
              >
                <Info className="w-3.5 h-3.5" />
              </button>

              {showTooltip && (
                <div className="absolute top-full left-0 mt-2.5 w-72 p-4 z-50 text-[11px] text-stone-900 dark:text-stone-100 animate-in fade-in duration-150 before:content-[''] before:absolute before:-top-3 before:left-0 before:w-full before:h-3 frosted-glass-card">
                  <div className="space-y-2.5">
                    <div>
                    </div>
                    <div>
                      <span className="text-stone-500 dark:text-stone-400 block text-[10px] font-medium tracking-wide">
                        Synthesis & Comparative RAG
                      </span>
                      <span className="font-semibold text-stone-900 dark:text-stone-100 text-xs">
                        {modelInfo.completion_model}
                      </span>
                    </div>

                    <div>
                      <span className="text-stone-500 dark:text-stone-400 block text-[10px] font-medium tracking-wide">
                        Dense Semantic Embeddings
                      </span>
                      <span className="font-semibold text-stone-900 dark:text-stone-100">
                        {modelInfo.embedding_model}{" "}
                        <span className="text-[10px] font-normal text-stone-500 dark:text-stone-400">
                          (768-dim)
                        </span>
                      </span>
                    </div>

                    <div>
                      <span className="text-stone-500 dark:text-stone-400 block text-[10px] font-medium tracking-wide">
                        Vector Indexing
                      </span>
                      <span className="font-medium text-stone-800 dark:text-stone-200">
                        Supabase PostgreSQL 17 + pgvector HNSW
                      </span>
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>

        {/* Mobile Quick Actions */}
        <div className="flex md:hidden items-center gap-1.5 shrink-0">
          <IndexedBadge compact />
          <UploadButton mobile />
        </div>
      </div>

      {/* Row 2 (Mobile) / Center (Desktop): Pool Selector & New Pool CTA */}
      <div className="flex items-center gap-2 w-full md:w-auto">
        <div className="flex-1 min-w-0 md:w-64 md:flex-initial">
          <PoolDropdown />
        </div>

        <Button
          variant={needsPool ? "primary" : "secondary"}
          size="md"
          onClick={() => setIsCreatePoolOpen(true)}
          title="Create New Talent Pool"
          icon={
            <FolderPlus
              className={`w-3.5 h-3.5 ${
                needsPool
                  ? "text-amber-400 dark:text-stone-950"
                  : "text-stone-600 dark:text-stone-400"
              }`}
            />
          }
          className="shrink-0"
        >
          <span className="md:hidden">Pool</span>
          <span className="hidden md:inline">New Pool</span>
        </Button>

        <div className="md:hidden flex items-center gap-1.5 shrink-0">
          <ThemeToggleButton mobile />
          <button
            type="button"
            onClick={handleSignOut}
            disabled={isSigningOut}
            title={userEmail ? `Sign out (${userEmail})` : "Sign out"}
            aria-label="Sign out"
            className="rounded-full p-1.5 min-h-[36px] min-w-[36px] text-stone-600 dark:text-stone-300 hover:text-stone-900 dark:hover:text-white bg-[#F7F6F2] dark:bg-[#262422] hover:bg-stone-200/70 dark:hover:bg-stone-700/60 border border-[#E6E4DD] dark:border-[#38342F] transition-all cursor-pointer inline-flex items-center justify-center shrink-0 disabled:opacity-50"
          >
            <LogOut className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {/* Desktop Right Actions */}
      <div className="hidden md:flex items-center gap-2 shrink-0">
        <IndexedBadge />
        <UploadButton />
        <ThemeToggleButton />
        {user && (
          <div className="inline-flex items-center gap-1.5 pl-1.5 pr-1 py-0.5 rounded-full bg-[#F7F6F2] dark:bg-[#262422] border border-[#E6E4DD] dark:border-[#38342F]">
            <span
              title={userEmail || "Signed in"}
              className="w-5 h-5 rounded-full bg-stone-900 dark:bg-amber-500 text-amber-400 dark:text-stone-950 text-[10px] font-semibold inline-flex items-center justify-center shrink-0"
            >
              {userInitial || <User className="w-3 h-3" />}
            </span>
            {userEmail && (
              <span
                title={userEmail}
                className="hidden lg:inline text-[11px] font-medium text-stone-700 dark:text-stone-300 max-w-[140px] truncate"
              >
                {userEmail}
              </span>
            )}
            <button
              type="button"
              onClick={handleSignOut}
              disabled={isSigningOut}
              title="Sign out"
              aria-label="Sign out"
              className="rounded-full p-1 text-stone-500 dark:text-stone-400 hover:text-stone-900 dark:hover:text-white hover:bg-stone-200/70 dark:hover:bg-stone-700/60 transition-colors cursor-pointer inline-flex items-center justify-center disabled:opacity-50"
            >
              <LogOut className="w-3.5 h-3.5" />
            </button>
          </div>
        )}
      </div>
    </header>
  );
}