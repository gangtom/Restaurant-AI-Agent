import React, { useState } from "react";
import { SlidersHorizontal } from "lucide-react";
import { GlassBoxDrawer } from "./components/GlassBoxDrawer";
import { GuestConcierge } from "./components/GuestConcierge";
import { useConciergeSocket } from "./hooks/useConciergeSocket";

export const App: React.FC = () => {
  const [drawerOpen, setDrawerOpen] = useState(false);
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

  return (
    <div className="relative flex h-screen w-screen overflow-hidden bg-[#FAF8F5]">
      {/* Primary Guest View (Default — Hospitality Taste) */}
      <div className="relative flex-1 overflow-hidden">
        {!drawerOpen && (
          <button
            type="button"
            onClick={() => setDrawerOpen(true)}
            className="fixed right-5 top-5 z-20 inline-flex items-center gap-2 rounded-full border border-[#E7E2DA] bg-white/90 px-3.5 py-2 text-xs font-medium text-[#44403C] shadow-sm backdrop-blur transition hover:border-[#B08D57] hover:text-[#1C1917]"
          >
            <SlidersHorizontal className="h-3.5 w-3.5 text-[#B08D57]" />
            <span>Glass-Box Inspector</span>
          </button>
        )}

        <GuestConcierge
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
      </div>

      {/* Collapsible Right Drawer — Interviewer Glass-Box Inspector */}
      <GlassBoxDrawer
        isOpen={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        connected={connected}
        mode={mode}
        onSwitchMode={switchMode}
        telemetryFeed={telemetryFeed}
      />
    </div>
  );
};

export default App;
