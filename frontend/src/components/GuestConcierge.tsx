import React, { useEffect, useRef, useState } from "react";
import {
  CalendarCheck,
  MapPin,
  Mic,
  MicOff,
  PhoneForwarded,
  Send,
  Sparkles,
  VolumeX,
} from "lucide-react";
import type { ChatMessage, OutletInfo, PipelineMode } from "../types";

interface GuestConciergeProps {
  outlets: OutletInfo[];
  selectedOutletId: string;
  onSelectOutlet: (outletId: string) => void;
  messages: ChatMessage[];
  ambientStatus: string;
  isProcessing: boolean;
  isSpeaking: boolean;
  fasterWhisperAvailable: boolean;
  mode?: PipelineMode;
  onSendText: (text: string) => void;
  onSendAudio: (audioB64: string, mimeType: string) => void;
  onBargeIn: () => void;
  embedded?: boolean;
}

const CURATED_PROMPTS: { label: string; text: string; outlet?: string }[] = [
  {
    label: "Chicago · Shellfish & Tree Nut Safety",
    text: "I'm severely allergic to tree nuts and shellfish — what mains are safe in Chicago?",
    outlet: "chi_west_loop",
  },
  {
    label: "Chicago · Duck Fat Fries Cross-Contact",
    text: "Are the Hand-Cut Duck Fat Fries safe if I have a shellfish allergy in Chicago?",
    outlet: "chi_west_loop",
  },
  {
    label: "Miami · Lácteos Ocultos (ES)",
    text: "¿Qué platos no tienen lácteos ocultos en Miami?",
    outlet: "mia_brickell",
  },
  {
    label: "NYC · Book 4-Top at 7:30 PM",
    text: "Please book a 4-top at 7:30 PM tomorrow in New York SoHo.",
    outlet: "nyc_soho",
  },
  {
    label: "SF · Dedicated Nut-Free Prep",
    text: "Is the Pacific Halibut safe for a tree nut anaphylaxis in San Francisco?",
    outlet: "sf_jackson_sq",
  },
  {
    label: "NYC · Dress Code & PDR",
    text: "What is the dress code and private dining minimum in New York SoHo?",
    outlet: "nyc_soho",
  },
];

const WAVE_BAR_HEIGHTS = [14, 24, 38, 28, 44, 32, 20, 36, 42, 26, 18, 30, 16];

export const GuestConcierge: React.FC<GuestConciergeProps> = ({
  outlets,
  selectedOutletId,
  onSelectOutlet,
  messages,
  ambientStatus,
  isProcessing,
  isSpeaking,
  fasterWhisperAvailable,
  mode = "cascaded",
  onSendText,
  onSendAudio,
  onBargeIn,
  embedded = false,
}) => {
  const [input, setInput] = useState("");
  const [isListening, setIsListening] = useState(false);
  const [liveTranscript, setLiveTranscript] = useState("");
  const endOfMessagesRef = useRef<HTMLDivElement | null>(null);
  const recognitionRef = useRef<{ stop: () => void } | null>(null);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const vadRafRef = useRef<number | null>(null);
  const silenceTimerRef = useRef<number | null>(null);
  const accumulatedTranscriptRef = useRef<string>("");
  const hasSentRef = useRef<boolean>(false);

  const SILENCE_TIMEOUT_MS = 1500;

  const activeOutlet = outlets.find((o) => o.id === selectedOutletId) ?? outlets[0];

  const clearSilenceTimer = () => {
    if (silenceTimerRef.current !== null) {
      window.clearTimeout(silenceTimerRef.current);
      silenceTimerRef.current = null;
    }
  };

  const stopMediaCapture = () => {
    if (vadRafRef.current !== null) {
      window.cancelAnimationFrame(vadRafRef.current);
      vadRafRef.current = null;
    }
    if (audioCtxRef.current) {
      void audioCtxRef.current.close();
      audioCtxRef.current = null;
    }
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== "inactive") {
      mediaRecorderRef.current.stop();
    }
    if (mediaStreamRef.current) {
      mediaStreamRef.current.getTracks().forEach((t) => t.stop());
      mediaStreamRef.current = null;
    }
  };

  const finalizeAndSendTranscript = () => {
    clearSilenceTimer();
    const finalSpoken = accumulatedTranscriptRef.current.trim();
    accumulatedTranscriptRef.current = "";
    setLiveTranscript("");
    setIsListening(false);
    if (finalSpoken && !hasSentRef.current) {
      hasSentRef.current = true;
      onSendText(finalSpoken);
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!input.trim()) return;
    onSendText(input);
    setInput("");
  };

  const startFasterWhisperRecording = async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      mediaStreamRef.current = stream;

      const mimeType = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
        ? "audio/webm;codecs=opus"
        : MediaRecorder.isTypeSupported("audio/webm")
          ? "audio/webm"
          : "audio/mp4";

      const recorder = new MediaRecorder(stream, { mimeType });
      const chunks: Blob[] = [];

      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunks.push(ev.data);
      };

      recorder.onstop = () => {
        setIsListening(false);
        setLiveTranscript("");
        const blob = new Blob(chunks, { type: mimeType });
        if (blob.size < 1000) return;
        const reader = new FileReader();
        reader.onloadend = () => {
          const dataUrl = String(reader.result || "");
          const base64 = dataUrl.split(",")[1] || "";
          if (base64) {
            onSendAudio(base64, mimeType);
          }
        };
        reader.readAsDataURL(blob);
      };

      // Web Audio RMS silence detector (auto-stop 1.5s after guest finishes speaking)
      const audioCtx = new AudioContext();
      audioCtxRef.current = audioCtx;
      const source = audioCtx.createMediaStreamSource(stream);
      const analyser = audioCtx.createAnalyser();
      analyser.fftSize = 1024;
      source.connect(analyser);
      const dataArray = new Uint8Array(analyser.fftSize);

      let heardSpeech = false;
      let silenceStartedAt: number | null = null;
      const SPEECH_RMS_THRESHOLD = 0.018;

      const monitorVolume = () => {
        if (!mediaRecorderRef.current || mediaRecorderRef.current.state !== "recording") {
          return;
        }
        analyser.getByteTimeDomainData(dataArray);
        let sumSq = 0;
        for (let i = 0; i < dataArray.length; i++) {
          const norm = (dataArray[i] - 128) / 128;
          sumSq += norm * norm;
        }
        const rms = Math.sqrt(sumSq / dataArray.length);
        const now = performance.now();

        if (rms > SPEECH_RMS_THRESHOLD) {
          heardSpeech = true;
          silenceStartedAt = null;
        } else if (heardSpeech) {
          if (silenceStartedAt === null) {
            silenceStartedAt = now;
          } else if (now - silenceStartedAt >= SILENCE_TIMEOUT_MS) {
            stopMediaCapture();
            return;
          }
        }
        vadRafRef.current = window.requestAnimationFrame(monitorVolume);
      };

      mediaRecorderRef.current = recorder;
      setIsListening(true);
      setLiveTranscript(
        mode === "native"
          ? "Recording for Gemini 4 Live (Native Audio)…"
          : "Recording for Faster-Whisper (auto-detects EN / ES / Spanglish)…"
      );
      recorder.start();
      vadRafRef.current = window.requestAnimationFrame(monitorVolume);
    } catch {
      setIsListening(false);
    }
  };

  const toggleMicrophone = () => {
    if (isSpeaking || isProcessing) {
      onBargeIn();
    }

    // Primary Path: Stream raw audio to backend (Gemini 4 Live in Native mode, or Faster-Whisper in Cascaded mode)
    if ((mode === "native" || fasterWhisperAvailable) && typeof MediaRecorder !== "undefined") {
      if (isListening) {
        stopMediaCapture();
        return;
      }
      void startFasterWhisperRecording();
      return;
    }

    // Fallback Path: Browser Web Speech API (default en-US; never force es-US on Miami)
    const SpeechRecognitionCtor =
      (window as unknown as Record<string, unknown>).SpeechRecognition ||
      (window as unknown as Record<string, unknown>).webkitSpeechRecognition;

    if (!SpeechRecognitionCtor) {
      return;
    }

    if (isListening && recognitionRef.current) {
      recognitionRef.current.stop();
      finalizeAndSendTranscript();
      return;
    }

    const recognition = new (SpeechRecognitionCtor as new () => {
      lang: string;
      continuous: boolean;
      interimResults: boolean;
      maxAlternatives: number;
      onresult: (event: {
        results: ArrayLike<{ isFinal?: boolean; 0: { transcript: string } }>;
      }) => void;
      onerror: () => void;
      onend: () => void;
      start: () => void;
      stop: () => void;
    })();
    recognition.lang = "en-US";
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;

    accumulatedTranscriptRef.current = "";
    hasSentRef.current = false;
    setLiveTranscript("");

    recognition.onresult = (event) => {
      let fullText = "";
      for (let i = 0; i < event.results.length; i++) {
        const segment = event.results[i]?.[0]?.transcript ?? "";
        fullText += segment;
      }
      const trimmed = fullText.trim();
      if (!trimmed) return;

      accumulatedTranscriptRef.current = trimmed;
      setLiveTranscript(trimmed);

      clearSilenceTimer();
      silenceTimerRef.current = window.setTimeout(() => {
        recognition.stop();
        finalizeAndSendTranscript();
      }, SILENCE_TIMEOUT_MS);
    };

    recognition.onerror = () => {
      clearSilenceTimer();
      accumulatedTranscriptRef.current = "";
      setLiveTranscript("");
      setIsListening(false);
    };

    recognition.onend = () => {
      if (!hasSentRef.current && accumulatedTranscriptRef.current.trim()) {
        finalizeAndSendTranscript();
      } else {
        clearSilenceTimer();
        setLiveTranscript("");
        setIsListening(false);
      }
    };

    recognitionRef.current = recognition;
    setIsListening(true);
    recognition.start();
  };

  const waveformActive = isListening || isProcessing || isSpeaking;

  useEffect(() => {
    endOfMessagesRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length, ambientStatus, isListening]);

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden bg-[#FAF8F5] text-[#1C1917]">
      {/* Header: Full editorial header in standalone mode, sleek city bar in embedded modal */}
      {embedded ? (
        <div className="border-b border-[#E7E2DA] bg-[#F3EFE8]/70 px-4 py-2.5">
          <div
            role="tablist"
            aria-label="Select Mercer & Vine Outlet"
            className="flex items-center gap-1 overflow-x-auto"
          >
            {outlets.map((outlet) => {
              const active = outlet.id === selectedOutletId;
              return (
                <button
                  key={outlet.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => onSelectOutlet(outlet.id)}
                  className={`shrink-0 rounded-full px-3 py-1 text-[11px] font-medium transition-all ${
                    active
                      ? "bg-[#1C1917] text-[#FAF8F5] shadow-sm"
                      : "text-[#57534E] hover:bg-white/70 hover:text-[#1C1917]"
                  }`}
                >
                  {outlet.city}
                </button>
              );
            })}
          </div>
          {activeOutlet && (
            <p className="mt-1.5 flex items-center gap-1.5 truncate text-[11px] text-[#78716C]">
              <MapPin className="h-3 w-3 shrink-0 text-[#B08D57]" />
              <span className="truncate">
                {activeOutlet.neighborhood} · Dinner {activeOutlet.open_time}–{activeOutlet.close_time}
              </span>
            </p>
          )}
        </div>
      ) : (
        <header className="border-b border-[#E7E2DA] px-6 py-6 md:px-12">
          <div className="mx-auto max-w-4xl">
            <p className="text-[11px] font-medium uppercase tracking-[0.28em] text-[#B08D57]">
              Mercer &amp; Vine Hospitality
            </p>
            <div className="mt-2 flex flex-col gap-4 md:flex-row md:items-end md:justify-between">
              <div>
                <h1 className="font-serif text-3xl font-medium tracking-tight text-[#1C1917] md:text-4xl">
                  Voice Concierge
                </h1>
                <p className="mt-1 text-sm text-[#57534E]">
                  Private dining, allergen-verified menus &amp; table reservations · English &amp; Español
                </p>
              </div>

              {/* City Selector Pill */}
              <div
                role="tablist"
                aria-label="Select Mercer & Vine Outlet"
                className="inline-flex flex-wrap gap-1 rounded-full border border-[#E7E2DA] bg-white/80 p-1 shadow-sm"
              >
                {outlets.map((outlet) => {
                  const active = outlet.id === selectedOutletId;
                  return (
                    <button
                      key={outlet.id}
                      type="button"
                      role="tab"
                      aria-selected={active}
                      onClick={() => onSelectOutlet(outlet.id)}
                      className={`rounded-full px-3.5 py-1.5 text-xs font-medium transition-all ${
                        active
                          ? "bg-[#1C1917] text-[#FAF8F5] shadow-sm"
                          : "text-[#57534E] hover:text-[#1C1917]"
                      }`}
                    >
                      {outlet.city}
                    </button>
                  );
                })}
              </div>
            </div>

            {activeOutlet && (
              <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-1 text-xs text-[#78716C]">
                <span className="inline-flex items-center gap-1.5">
                  <MapPin className="h-3.5 w-3.5 text-[#B08D57]" />
                  {activeOutlet.neighborhood} · {activeOutlet.cuisine}
                </span>
                <span>
                  Dinner {activeOutlet.open_time} – {activeOutlet.close_time}
                </span>
                <span>PDR up to {activeOutlet.pdr_capacity} guests</span>
              </div>
            )}
          </div>
        </header>
      )}

      {/* Sticky Voice Mic, Waveform & Ambient Status Bar (always visible without scrolling) */}
      <div
        className={`shrink-0 border-b border-[#E7E2DA] bg-white/92 backdrop-blur-sm ${
          embedded ? "px-4 py-3" : "px-6 py-4 md:px-12"
        }`}
      >
        <div className={embedded ? "" : "mx-auto max-w-4xl"}>
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-3">
              <button
                id="concierge-mic-btn"
                type="button"
                onClick={toggleMicrophone}
                aria-label={isListening ? "Stop listening" : "Speak to concierge"}
                className={`flex shrink-0 items-center justify-center rounded-full border transition-all ${
                  embedded ? "h-10 w-10" : "h-12 w-12"
                } ${
                  isListening
                    ? "border-[#B08D57] bg-[#B08D57] text-white shadow-md"
                    : "border-[#B08D57]/50 bg-[#FAF8F5] text-[#1C1917] hover:border-[#B08D57] hover:bg-[#F4EFE6]"
                }`}
              >
                {isListening ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
              </button>
              <div>
                <p className={`font-serif text-[#1C1917] ${embedded ? "text-base" : "text-lg"}`}>
                  {isListening
                    ? "Listening…"
                    : isProcessing
                      ? "Consulting the dining room…"
                      : isSpeaking
                        ? "Concierge speaking…"
                        : "Tap to speak"}
                </p>
                <p className="text-[11px] text-[#78716C]">
                  English, Spanish, or Spanglish
                </p>
              </div>
            </div>

            {/* Animated Waveform */}
            <div className="flex items-center gap-2">
              <div className="flex h-9 items-center gap-[3px]" aria-hidden="true">
                {(embedded ? WAVE_BAR_HEIGHTS.slice(0, 9) : WAVE_BAR_HEIGHTS).map((height, idx) => (
                  <span
                    key={idx}
                    style={{
                      height: `${
                        waveformActive
                          ? embedded
                            ? Math.round(height * 0.72)
                            : height
                          : Math.max(7, Math.round(height * 0.28))
                      }px`,
                      animationDelay: `${idx * 90}ms`,
                    }}
                    className={`w-[3px] rounded-full transition-all duration-300 ${
                      waveformActive ? "wave-bar bg-[#B08D57]" : "bg-[#D6CFC5]"
                    }`}
                  />
                ))}
              </div>
              {(isSpeaking || isProcessing) && (
                <button
                  type="button"
                  onClick={onBargeIn}
                  className="inline-flex items-center gap-1 rounded-full border border-[#E7E2DA] bg-[#FAF8F5] px-2.5 py-1 text-[11px] text-[#57534E] hover:border-[#B08D57] hover:text-[#1C1917]"
                >
                  <VolumeX className="h-3 w-3" />
                  Stop
                </button>
              )}
            </div>
          </div>

          {/* Live Ambient Status / Interim Speech Preview Card */}
          {(isListening || ambientStatus) && (
            <div className="mt-2.5 flex items-center gap-2 rounded-xl border border-[#B08D57]/25 bg-[#F4EFE6]/75 px-3 py-1.5 text-[11px] text-[#44403C]">
              <Sparkles className="h-3.5 w-3.5 shrink-0 text-[#B08D57]" />
              <span className="italic">
                {isListening
                  ? liveTranscript
                    ? `Hearing: "${liveTranscript}" (pause to send)`
                    : "Listening… speak naturally and pause when finished."
                  : ambientStatus}
              </span>
            </div>
          )}
        </div>
      </div>

      {/* Scrollable Conversation Thread */}
      <div
        className={`editorial-scroll min-h-0 flex-1 overflow-y-auto ${
          embedded ? "px-4 py-4" : "px-6 py-6 md:px-12"
        }`}
      >
        <div className={`mx-auto flex flex-col ${embedded ? "gap-4" : "max-w-4xl gap-6"}`}>

          {/* Conversation Transcript */}
          <section className="flex flex-col gap-3">
            {messages.map((msg) => {
              const isCallbackCard =
                msg.escalateToHost && msg.text.toLowerCase().includes("callback");
              return (
                <div
                  key={msg.id}
                  className={`flex flex-col ${msg.role === "guest" ? "items-end" : "items-start"}`}
                >
                  <div
                    className={`${
                      embedded ? "max-w-[90%] px-4 py-3 text-[13px]" : "max-w-[85%] px-5 py-3.5 text-sm"
                    } rounded-2xl leading-relaxed ${
                      msg.role === "guest"
                        ? "bg-[#1C1917] text-[#FAF8F5]"
                        : "border border-[#E7E2DA] bg-white text-[#1C1917] shadow-[0_1px_12px_rgba(28,25,23,0.03)]"
                    }`}
                  >
                    <p className="whitespace-pre-wrap">{msg.text.replace(/\*\*/g, "")}</p>

                    {/* Hospitality Reservation Confirmation Card */}
                    {msg.reservation && (
                      <div className="mt-2.5 flex items-start gap-2.5 rounded-xl border border-[#B08D57]/35 bg-[#FAF8F5] p-3 text-xs text-[#1C1917]">
                        <CalendarCheck className="mt-0.5 h-4 w-4 shrink-0 text-[#B08D57]" />
                        <div>
                          <p className="font-serif text-sm font-medium text-[#1C1917]">
                            Reservation Confirmed · {msg.reservation.confirmation_code}
                          </p>
                          <p className="mt-0.5 text-[11px] text-[#57534E]">
                            Party of {msg.reservation.party_size} · {msg.reservation.reservation_date}{" "}
                            at {msg.reservation.start_time} – {msg.reservation.end_time}
                            {msg.reservation.table_code ? ` · Table ${msg.reservation.table_code}` : ""}
                          </p>
                        </div>
                      </div>
                    )}

                    {/* Hospitality Host Escalation / Callback Card */}
                    {msg.escalateToHost && (
                      <div className="mt-2.5 flex items-start gap-2.5 rounded-xl border border-[#B08D57]/45 bg-[#F4EFE6] p-3 text-xs text-[#1C1917]">
                        <PhoneForwarded className="mt-0.5 h-4 w-4 shrink-0 text-[#B08D57]" />
                        <div>
                          <p className="font-serif text-sm font-medium text-[#1C1917]">
                            {isCallbackCard
                              ? "Host Desk Callback Scheduled"
                              : "Connecting You With Our Host & Chef"}
                          </p>
                          <p className="mt-0.5 text-[11px] text-[#57534E]">
                            {isCallbackCard
                              ? "Our dining room host desk has received your contact details and will reach out personally."
                              : "Out of an abundance of caution for your culinary safety, our dining room team is reviewing this request directly."}
                          </p>
                        </div>
                      </div>
                    )}
                  </div>
                  <span className="mt-1 px-1 text-[10px] text-[#A8A29E]">{msg.timestamp}</span>
                </div>
              );
            })}
            <div ref={endOfMessagesRef} />
          </section>

          {/* Curated Hospitality Prompts (shown cleanly when starting out) */}
          {messages.length <= 2 && (
            <section className="pt-1">
              <p className="mb-2 text-[10px] uppercase tracking-[0.2em] text-[#78716C]">
                Suggested Inquiries
              </p>
              <div className="flex flex-wrap gap-1.5">
                {(embedded ? CURATED_PROMPTS.slice(0, 4) : CURATED_PROMPTS).map((item) => (
                  <button
                    key={item.label}
                    type="button"
                    onClick={() => {
                      if (item.outlet && item.outlet !== selectedOutletId) {
                        onSelectOutlet(item.outlet);
                      }
                      onSendText(item.text);
                    }}
                    className="rounded-full border border-[#E7E2DA] bg-white/85 px-3 py-1.5 text-[11px] text-[#44403C] transition hover:border-[#B08D57] hover:bg-[#F4EFE6] hover:text-[#1C1917]"
                  >
                    {item.label}
                  </button>
                ))}
              </div>
            </section>
          )}
        </div>
      </div>

      {/* Understated Concierge Input Footer */}
      <div
        className={`border-t border-[#E7E2DA] bg-[#FAF8F5] ${
          embedded ? "px-4 py-3" : "px-6 py-4 md:px-12"
        }`}
      >
        <form
          onSubmit={handleSubmit}
          className={`mx-auto flex items-center gap-2 ${embedded ? "" : "max-w-4xl gap-3"}`}
        >
          <input
            id="concierge-text-input"
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Ask about allergens, menus, or book a table…"
            className={`flex-1 rounded-full border border-[#E7E2DA] bg-white text-[#1C1917] placeholder-[#A8A29E] outline-none transition focus:border-[#B08D57] ${
              embedded ? "px-4 py-2.5 text-xs" : "px-5 py-3 text-sm"
            }`}
          />
          <button
            id="concierge-send-btn"
            type="submit"
            disabled={!input.trim()}
            className={`inline-flex items-center gap-1.5 rounded-full bg-[#1C1917] text-[11px] font-medium uppercase tracking-[0.16em] text-[#FAF8F5] transition hover:bg-[#B08D57] disabled:opacity-40 ${
              embedded ? "h-9 px-4" : "h-11 px-5"
            }`}
          >
            <span>Send</span>
            <Send className="h-3.5 w-3.5" />
          </button>
        </form>
      </div>
    </div>
  );
};
