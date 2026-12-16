import React from "react";
import { Mic, Minus, SlidersHorizontal, X } from "lucide-react";
import { GuestConcierge } from "./GuestConcierge";
import type { ChatMessage, OutletInfo, PipelineMode } from "../types";

interface ConciergeModalProps {
  isOpen: boolean;
  onOpen: () => void;
  onMinimize: () => void;
  onClose: () => void;
  onOpenGlassBox: () => void;
  connected: boolean;
  mode?: PipelineMode;
  outlets: OutletInfo[];
  selectedOutletId: string;
  onSelectOutlet: (outletId: string) => void;
  messages: ChatMessage[];
  ambientStatus: string;
  isProcessing: boolean;
  isSpeaking: boolean;
  fasterWhisperAvailable: boolean;
  onSendText: (text: string) => void;
  onSendAudio: (audioB64: string, mimeType: string) => void;
  onBargeIn: () => void;
}

export const ConciergeModal: React.FC<ConciergeModalProps> = ({
  isOpen,
  onOpen,
  onMinimize,
  onClose,
  onOpenGlassBox,
  connected,
  mode = "cascaded",
  outlets,
  selectedOutletId,
  onSelectOutlet,
  messages,
  ambientStatus,
  isProcessing,
  isSpeaking,
  fasterWhisperAvailable,
  onSendText,
  onSendAudio,
  onBargeIn,
}) => {
  const activeOutlet = outlets.find((o) => o.id === selectedOutletId);
  const userTurnCount = messages.filter((m) => m.role === "guest").length;

  return (
    <>
      {/* Collapsed Floating Tactile Launcher */}
      {!isOpen && (
        <button
          id="concierge-launcher"
          type="button"
          onClick={onOpen}
          aria-label="Open Mercer & Vine Voice Concierge"
          className="animate-soft-float group fixed bottom-5 right-5 z-40 flex items-center gap-3.5 rounded-full border border-[#B08D57]/45 bg-[#1C1917] py-2.5 pl-3 pr-5 text-left text-[#FAF8F5] shadow-[0_14px_40px_rgba(28,25,23,0.32)] transition duration-300 hover:scale-[1.02] hover:border-[#D4B483] hover:bg-[#26221F] sm:bottom-7 sm:right-7"
        >
          <span className="relative flex h-11 w-11 items-center justify-center rounded-full bg-[#B08D57] text-[#FAF8F5] shadow-inner transition group-hover:bg-[#C29E66]">
            <Mic className="h-5 w-5" />
            {connected && (
              <span
                className="absolute -right-0.5 -top-0.5 h-3 w-3 rounded-full border-2 border-[#1C1917] bg-emerald-400"
                title="Concierge Online"
              />
            )}
          </span>
          <span className="flex flex-col">
            <span className="font-serif text-base font-medium leading-tight tracking-wide text-[#FAF8F5]">
              Maître D&apos; Concierge
            </span>
            <span className="mt-0.5 text-[11px] text-[#D6D3D1]">
              {userTurnCount > 0
                ? `Resume conversation (${userTurnCount}) · ${activeOutlet?.city ?? "Mercer & Vine"}`
                : "Voice & Chat · English / Español"}
            </span>
          </span>
        </button>
      )}

      {/* Expanded Floating Concierge Modal */}
      {isOpen && (
        <div
          id="concierge-modal"
          role="dialog"
          aria-label="Mercer & Vine Voice Concierge"
          className="animate-modal-reveal fixed bottom-0 right-0 z-40 flex h-[90vh] w-full flex-col overflow-hidden rounded-t-3xl border border-[#E7E2DA] bg-[#FAF8F5] shadow-[0_24px_80px_rgba(28,25,23,0.28)] sm:bottom-6 sm:right-6 sm:h-[min(690px,calc(100vh-3rem))] sm:w-[435px] sm:rounded-3xl"
        >
          {/* Editorial Modal Header with Intuitive Minimize & Close */}
          <div className="flex items-center justify-between border-b border-[#E7E2DA] bg-[#1C1917] px-5 py-3.5 text-[#FAF8F5]">
            <div className="flex items-center gap-3">
              <span className="flex h-8 w-8 items-center justify-center rounded-full bg-[#B08D57]/20 text-[#D4B483] ring-1 ring-[#B08D57]/40">
                <Mic className="h-4 w-4" />
              </span>
              <div>
                <div className="flex items-center gap-2">
                  <h2 className="font-serif text-lg font-medium leading-none tracking-wide text-[#FAF8F5]">
                    Mercer &amp; Vine
                  </h2>
                  <span
                    className={`h-2 w-2 rounded-full ${connected ? "bg-emerald-400" : "bg-amber-400"}`}
                    title={connected ? "Live WebSocket Connected" : "Connecting..."}
                  />
                </div>
                <p className="mt-0.5 text-[10px] uppercase tracking-[0.2em] text-[#D4B483]">
                  Voice Concierge · EN / ES
                </p>
              </div>
            </div>

            <div className="flex items-center gap-1">
              <button
                id="modal-glassbox-btn"
                type="button"
                onClick={onOpenGlassBox}
                title="Open Glass-Box Inspector"
                aria-label="Open Glass-Box Inspector"
                className="rounded-full p-2 text-[#D6D3D1] transition hover:bg-[#FAF8F5]/10 hover:text-[#D4B483]"
              >
                <SlidersHorizontal className="h-4 w-4" />
              </button>
              <button
                id="concierge-minimize-btn"
                type="button"
                onClick={onMinimize}
                title="Minimize Concierge"
                aria-label="Minimize Concierge"
                className="rounded-full p-2 text-[#D6D3D1] transition hover:bg-[#FAF8F5]/10 hover:text-[#FAF8F5]"
              >
                <Minus className="h-4 w-4" />
              </button>
              <button
                id="concierge-close-btn"
                type="button"
                onClick={onClose}
                title="Close Concierge"
                aria-label="Close Concierge"
                className="rounded-full p-2 text-[#D6D3D1] transition hover:bg-[#FAF8F5]/10 hover:text-[#FAF8F5]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>

          {/* Embedded Guest Concierge Body */}
          <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
            <GuestConcierge
              embedded
              mode={mode}
              outlets={outlets}
              selectedOutletId={selectedOutletId}
              onSelectOutlet={onSelectOutlet}
              messages={messages}
              ambientStatus={ambientStatus}
              isProcessing={isProcessing}
              isSpeaking={isSpeaking}
              fasterWhisperAvailable={fasterWhisperAvailable}
              onSendText={onSendText}
              onSendAudio={onSendAudio}
              onBargeIn={onBargeIn}
            />
          </div>
        </div>
      )}
    </>
  );
};
