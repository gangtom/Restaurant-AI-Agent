import { useCallback, useEffect, useRef, useState } from "react";
import type { ChatMessage, OutletInfo, PipelineMode, TurnTelemetry } from "../types";

const DEFAULT_OUTLETS: OutletInfo[] = [
  {
    id: "nyc_soho",
    name: "Mercer & Vine — New York (SoHo)",
    city: "New York",
    neighborhood: "SoHo",
    cuisine: "Contemporary American",
    address: "142 Mercer Street, New York, NY 10012",
    open_time: "17:00",
    last_seating_time: "21:30",
    close_time: "23:00",
    dress_code: "Strict smart-elegant attire required.",
    pdr_capacity: 18,
  },
  {
    id: "sf_jackson_sq",
    name: "Mercer & Vine — San Francisco (Jackson Square)",
    city: "San Francisco",
    neighborhood: "Jackson Square",
    cuisine: "Coastal Californian Tasting & À La Carte",
    address: "468 Jackson Street, San Francisco, CA 94111",
    open_time: "17:00",
    last_seating_time: "21:30",
    close_time: "23:00",
    dress_code: "Smart casual to cocktail attire.",
    pdr_capacity: 12,
  },
  {
    id: "chi_west_loop",
    name: "Mercer & Vine — Chicago (West Loop)",
    city: "Chicago",
    neighborhood: "West Loop",
    cuisine: "Wood-Fired Steakhouse & Raw Bar",
    address: "824 W Fulton Market, Chicago, IL 60607",
    open_time: "17:00",
    last_seating_time: "21:30",
    close_time: "23:00",
    dress_code: "Upscale casual; collared shirts preferred.",
    pdr_capacity: 14,
  },
  {
    id: "mia_brickell",
    name: "Mercer & Vine — Miami (Brickell)",
    city: "Miami",
    neighborhood: "Brickell",
    cuisine: "Latin-Inspired Coastal Fine Dining",
    address: "901 Brickell Bay Drive, Miami, FL 33131",
    open_time: "17:00",
    last_seating_time: "22:00",
    close_time: "23:30",
    dress_code: "Resort elegant / cocktail chic.",
    pdr_capacity: 16,
  },
];

export function useConciergeSocket() {
  const wsRef = useRef<WebSocket | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const audioUrlRef = useRef<string | null>(null);
  const [connected, setConnected] = useState(false);
  const [mode, setMode] = useState<PipelineMode>("cascaded");
  const [outletId, setOutletId] = useState<string>("nyc_soho");
  const [outlets, setOutlets] = useState<OutletInfo[]>(DEFAULT_OUTLETS);
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      id: "welcome",
      role: "concierge",
      text: "Good evening, and welcome to Mercer & Vine. I would be delighted to help you in English or Spanish with reservations up to two months ahead, menus, or allergen guidance across New York, San Francisco, Chicago, and Miami.",
      timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
    },
  ]);
  const [ambientStatus, setAmbientStatus] = useState<string>("");
  const [telemetryFeed, setTelemetryFeed] = useState<TurnTelemetry[]>([]);
  const [isProcessing, setIsProcessing] = useState(false);
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [fasterWhisperAvailable, setFasterWhisperAvailable] = useState(false);

  const stopAudioPlayback = useCallback(() => {
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current = null;
    }
    if (audioUrlRef.current) {
      URL.revokeObjectURL(audioUrlRef.current);
      audioUrlRef.current = null;
    }
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    setIsSpeaking(false);
  }, []);

  const playServerAudio = useCallback(
    (audioB64: string, mimeType = "audio/wav") => {
      if (typeof window === "undefined" || !audioB64) return;
      stopAudioPlayback();
      try {
        const binary = window.atob(audioB64);
        const bytes = new Uint8Array(binary.length);
        for (let i = 0; i < binary.length; i++) {
          bytes[i] = binary.charCodeAt(i);
        }
        const blob = new Blob([bytes], { type: mimeType });
        const url = URL.createObjectURL(blob);
        audioUrlRef.current = url;
        const audio = new Audio(url);
        audioRef.current = audio;

        const cleanup = () => {
          setIsSpeaking(false);
          if (audioRef.current === audio) {
            audioRef.current = null;
          }
          if (audioUrlRef.current === url) {
            URL.revokeObjectURL(url);
            audioUrlRef.current = null;
          }
        };

        audio.onplay = () => setIsSpeaking(true);
        audio.onended = cleanup;
        audio.onerror = cleanup;
        void audio.play().catch(cleanup);
      } catch {
        setIsSpeaking(false);
      }
    },
    [stopAudioPlayback]
  );

  const speakBrowserTTS = useCallback(
    (text: string, language?: string) => {
      if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
      stopAudioPlayback();

      // Format text for natural spoken hospitality (never read 10-digit phone numbers as billions)
      let clean = text.replace(/\*\*/g, "");
      clean = clean.replace(
        /\b(?:\+?1[-.\s]?)?\(?(\d{3})\)?[-.\s]?(\d{3})[-.\s]?(\d{4})\b/g,
        (_match, a: string, b: string, c: string) =>
          `${a.split("").join(" ")}, ${b.split("").join(" ")}, ${c.split("").join(" ")}`
      );
      clean = clean
        .replace(/\bnyc_soho\b/g, "New York SoHo")
        .replace(/\bsf_jackson_sq\b/g, "San Francisco Jackson Square")
        .replace(/\bchi_west_loop\b/g, "Chicago West Loop")
        .replace(/\bmia_brickell\b/g, "Miami Brickell");

      const utterance = new SpeechSynthesisUtterance(clean);
      const isSpanish = language === "es" || language === "spanglish";
      utterance.lang = isSpanish ? "es-US" : "en-US";
      utterance.rate = 0.94;
      utterance.pitch = 1.0;

      // Pick a warm, natural voice (prefers macOS Enhanced/Premium & Google Neural voices)
      const voices = window.speechSynthesis.getVoices();
      if (voices.length > 0) {
        const preferredNames = isSpanish
          ? ["Paulina", "Monica", "Google español", "Marisol", "Isabela"]
          : [
              "Ava (Premium)",
              "Zoe (Premium)",
              "Samantha (Enhanced)",
              "Serena (Premium)",
              "Google US English",
              "Samantha",
              "Karen",
              "Moira",
              "Serena",
            ];
        let chosen: SpeechSynthesisVoice | undefined;
        for (const name of preferredNames) {
          chosen = voices.find((v) => v.name.toLowerCase().includes(name.toLowerCase()));
          if (chosen) break;
        }
        if (!chosen) {
          const prefix = isSpanish ? "es" : "en";
          chosen = voices.find((v) => v.lang.toLowerCase().startsWith(prefix));
        }
        if (chosen) {
          utterance.voice = chosen;
        }
      }

      utterance.onstart = () => setIsSpeaking(true);
      utterance.onend = () => setIsSpeaking(false);
      utterance.onerror = () => setIsSpeaking(false);
      window.speechSynthesis.speak(utterance);
    },
    [stopAudioPlayback]
  );

  useEffect(() => {
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = `${protocol}//${window.location.host}/ws/concierge`;
    const ws = new WebSocket(wsUrl);
    wsRef.current = ws;

    ws.onopen = () => setConnected(true);
    ws.onclose = () => setConnected(false);
    ws.onerror = () => setConnected(false);

    ws.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);
        if (data.type === "session_ready") {
          if (data.mode) setMode(data.mode);
          if (data.outlet_id) setOutletId(data.outlet_id);
          if (typeof data.faster_whisper_available === "boolean") {
            setFasterWhisperAvailable(data.faster_whisper_available);
          }
          if (Array.isArray(data.outlets) && data.outlets.length > 0) {
            setOutlets(data.outlets);
          }
        } else if (data.type === "mode_updated") {
          setMode(data.mode);
        } else if (data.type === "outlet_updated") {
          setOutletId(data.outlet_id);
        } else if (data.type === "ambient_status") {
          setAmbientStatus(data.status || "");
        } else if (data.type === "transcript" && data.text) {
          setMessages((prev) => [
            ...prev,
            {
              id: `${Date.now()}-guest-stt`,
              role: "guest",
              text: data.text,
              timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
            },
          ]);
        } else if (data.type === "assistant_text") {
          setIsProcessing(false);
          const msg: ChatMessage = {
            id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
            role: "concierge",
            text: data.text,
            timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
            language: data.language,
            escalateToHost: Boolean(data.escalate_to_host),
            reservation: data.reservation ?? null,
          };
          setMessages((prev) => [...prev, msg]);
          if (data.tts_engine === "browser_speech_fallback") {
            speakBrowserTTS(data.text, data.language);
          }
        } else if (data.type === "assistant_audio" && data.audio_b64) {
          playServerAudio(data.audio_b64, data.mime_type || "audio/wav");
        } else if (data.type === "telemetry" && data.payload) {
          setTelemetryFeed((prev) => [data.payload as TurnTelemetry, ...prev].slice(0, 40));
        } else if (data.type === "barge_in_ack") {
          setIsProcessing(false);
          stopAudioPlayback();
        }
      } catch {
        // Ignore malformed frames
      }
    };

    return () => {
      stopAudioPlayback();
      ws.close();
    };
  }, [playServerAudio, speakBrowserTTS, stopAudioPlayback]);

  const switchMode = useCallback((nextMode: PipelineMode) => {
    setMode(nextMode);
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: "mode_switch", mode: nextMode }));
    }
  }, []);

  const selectOutlet = useCallback((nextOutletId: string) => {
    setOutletId(nextOutletId);
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: "outlet_select", outlet_id: nextOutletId }));
    }
  }, []);

  const sendText = useCallback(
    (text: string) => {
      const trimmed = text.trim();
      if (!trimmed) return;
      stopAudioPlayback();
      setMessages((prev) => [
        ...prev,
        {
          id: `${Date.now()}-guest`,
          role: "guest",
          text: trimmed,
          timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
        },
      ]);
      setIsProcessing(true);
      setAmbientStatus("Listening to your request...");
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(
          JSON.stringify({
            type: "user_text",
            text: trimmed,
            mode,
            outlet_id: outletId,
          })
        );
      }
    },
    [mode, outletId, stopAudioPlayback]
  );

  const sendAudio = useCallback(
    (audioB64: string, mimeType: string) => {
      if (!audioB64) return;
      stopAudioPlayback();
      setIsProcessing(true);
      setAmbientStatus(
        mode === "native"
          ? "Speaking with Gemini 4 Live (Native Audio)..."
          : "Transcribing via Faster-Whisper (EN / ES auto-detect)..."
      );
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(
          JSON.stringify({
            type: "user_audio",
            audio_b64: audioB64,
            mime_type: mimeType,
            mode,
            outlet_id: outletId,
          })
        );
      }
    },
    [mode, outletId, stopAudioPlayback]
  );

  const triggerBargeIn = useCallback(() => {
    stopAudioPlayback();
    setIsProcessing(false);
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: "barge_in" }));
    }
  }, [stopAudioPlayback]);

  return {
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
  };
}
