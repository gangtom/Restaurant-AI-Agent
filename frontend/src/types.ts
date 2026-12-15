export type PipelineMode = "native" | "cascaded";

export interface OutletInfo {
  id: string;
  name: string;
  city: string;
  neighborhood: string;
  cuisine: string;
  address: string;
  open_time: string;
  last_seating_time: string;
  close_time: string;
  dress_code: string;
  pdr_capacity: number;
}

export interface ReservationSummary {
  confirmation_code: string;
  outlet_id: string;
  table_code?: string;
  section?: string;
  reservation_date: string;
  start_time: string;
  end_time: string;
  party_size: number;
  status: string;
}

export interface ChatMessage {
  id: string;
  role: "guest" | "concierge";
  text: string;
  timestamp: string;
  language?: string;
  escalateToHost?: boolean;
  reservation?: ReservationSummary | null;
}

export interface LatencyBreakdown {
  stt_ms: number;
  routing_ms: number;
  tool_ms: number;
  llm_ms: number;
  tts_ms: number;
  total_ms: number;
}

export interface TurnTelemetry {
  turn_id: string;
  session_id: string;
  timestamp: string;
  mode: PipelineMode;
  language: "en" | "es" | "spanglish";
  outlet_id: string;
  intent: string;
  router_target: string;
  routing_reason: string;
  fallback_used: boolean;
  ontology_nodes_visited: string[];
  graph_paths: string[][];
  safety_verdict: string;
  escalate_to_host: boolean;
  ttfa_ms: number;
  latency: LatencyBreakdown;
  ambient_status: string;
  user_transcript: string;
}
