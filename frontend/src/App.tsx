import React, { useCallback, useEffect, useRef, useState } from "react";
import { ConciergeModal } from "./components/ConciergeModal";
import { GlassBoxDrawer } from "./components/GlassBoxDrawer";
import { LuxuryBrandSite } from "./components/LuxuryBrandSite";
import { useConciergeSocket } from "./hooks/useConciergeSocket";

const AUTO_OPEN_DELAY_MS = 25_000;

export const App: React.FC = () => {
  const [conciergeOpen, setConciergeOpen] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const userInteractedRef = useRef(false);

  const {
    connected,
    mode,
    outletId,
    outlets,
    messages,
    ambientStatus,
    telemetryFeed,
    isProcessing,
    isSpeaking,
    fasterWhisperAvailable,
    switchMode,
    selectOutlet,
    sendText,
    sendAudio,
    triggerBargeIn,
  } = useConciergeSocket();

  // Gently auto-open the Concierge modal after ~25 seconds on the page,
  // unless the visitor has already opened or dismissed it.
  useEffect(() => {
    const timer = window.setTimeout(() => {
      if (!userInteractedRef.current) {
        setConciergeOpen(true);
      }
    }, AUTO_OPEN_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, []);

  const handleOpenConcierge = useCallback(
    (targetOutletId?: string, prefillPrompt?: string) => {
      userInteractedRef.current = true;
      if (targetOutletId && targetOutletId !== outletId) {
        selectOutlet(targetOutletId);
      }
      setConciergeOpen(true);
      if (prefillPrompt) {
        window.setTimeout(() => {
          sendText(prefillPrompt);
        }, 120);
      }
    },
    [outletId, selectOutlet, sendText]
  );

  const handleCollapseConcierge = useCallback(() => {
    userInteractedRef.current = true;
    setConciergeOpen(false);
  }, []);

  return (
    <div className="relative min-h-screen w-full bg-[#FAF8F5]">
      {/* Flagship Luxury Brand Website */}
      <LuxuryBrandSite
        outlets={outlets}
        selectedOutletId={outletId}
        onOpenConcierge={handleOpenConcierge}
        onOpenGlassBox={() => setDrawerOpen(true)}
      />

      {/* Seamless Floating Voice Concierge (Collapsed on load, auto-opens at ~25s) */}
      <ConciergeModal
        isOpen={conciergeOpen}
        onOpen={() => handleOpenConcierge()}
        onMinimize={handleCollapseConcierge}
        onClose={handleCollapseConcierge}
        onOpenGlassBox={() => setDrawerOpen(true)}
        connected={connected}
        mode={mode}
        outlets={outlets}
        selectedOutletId={outletId}
        onSelectOutlet={selectOutlet}
        messages={messages}
        ambientStatus={ambientStatus}
        isProcessing={isProcessing}
        isSpeaking={isSpeaking}
        fasterWhisperAvailable={fasterWhisperAvailable}
        onSendText={sendText}
        onSendAudio={sendAudio}
        onBargeIn={triggerBargeIn}
      />

      {/* Collapsible Right Drawer — Interviewer Glass-Box Inspector */}
      {drawerOpen && (
        <div
          className="fixed inset-0 z-50 flex justify-end bg-[#1C1917]/30 backdrop-blur-[2px]"
          onClick={() => setDrawerOpen(false)}
        >
          <div className="h-full" onClick={(e) => e.stopPropagation()}>
            <GlassBoxDrawer
              isOpen={drawerOpen}
              onClose={() => setDrawerOpen(false)}
              connected={connected}
              mode={mode}
              onSwitchMode={switchMode}
              telemetryFeed={telemetryFeed}
            />
          </div>
        </div>
      )}
    </div>
  );
};

export default App;
