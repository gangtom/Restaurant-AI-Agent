import React from "react";
import {
  Activity,
  ChevronRight,
  Cpu,
  GitBranch,
  ShieldAlert,
  ShieldCheck,
  Timer,
} from "lucide-react";
import type { PipelineMode, TurnTelemetry } from "../types";

interface GlassBoxDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  connected: boolean;
  mode: PipelineMode;
  onSwitchMode: (mode: PipelineMode) => void;
  telemetryFeed: TurnTelemetry[];
}

function verdictBadgeClass(verdict: string): string {
  if (verdict === "SAFE") {
    return "border-emerald-500/30 bg-emerald-500/15 text-emerald-300";
  }
  if (verdict.startsWith("ABSTAIN")) {
    return "border-amber-500/40 bg-amber-500/15 text-amber-300";
  }
  if (verdict.startsWith("UNSAFE")) {
    return "border-rose-500/40 bg-rose-500/15 text-rose-300";
  }
  return "border-stone-600 bg-stone-800 text-stone-300";
}

export const GlassBoxDrawer: React.FC<GlassBoxDrawerProps> = ({
  isOpen,
  onClose,
  connected,
  mode,
  onSwitchMode,
  telemetryFeed,
}) => {
  if (!isOpen) return null;

  const cascadedTurns = telemetryFeed.filter((t) => t.mode === "cascaded");
  const slmOffloadCount = cascadedTurns.filter((t) => t.router_target === "ollama_slm").length;
  const slmOffloadPct =
    cascadedTurns.length > 0 ? Math.round((slmOffloadCount / cascadedTurns.length) * 100) : 0;

  const avgTtfa =
    telemetryFeed.length > 0
      ? Math.round(
          telemetryFeed.reduce((acc, item) => acc + item.ttfa_ms, 0) / telemetryFeed.length
        )
      : 0;

  const escalationCount = telemetryFeed.filter((t) => t.escalate_to_host).length;

  return (
    <aside
      aria-label="Glass-Box Inspector"
      className="flex h-full w-full max-w-[440px] shrink-0 flex-col border-l border-stone-800 bg-[#141210] text-stone-100 shadow-2xl"
    >
      {/* Inspector Header */}
      <div className="flex items-center justify-between border-b border-stone-800 px-5 py-4">
        <div className="flex items-center gap-2.5">
          <Activity className="h-4 w-4 text-[#B08D57]" />
          <div>
            <h2 className="font-mono text-xs font-semibold uppercase tracking-[0.18em] text-stone-100">
              Glass-Box Inspector
            </h2>
            <p className="text-[11px] text-stone-400">
              {connected ? "WebSocket Live" : "Connecting…"} · $0 Cloud Spend Architecture
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="rounded-lg border border-stone-700 p-1.5 text-stone-400 hover:border-stone-500 hover:text-stone-100"
          aria-label="Collapse Glass-Box Inspector"
        >
          <ChevronRight className="h-4 w-4" />
        </button>
      </div>

      {/* Live Pipeline Toggle (Track A vs Track B) */}
      <div className="border-b border-stone-800 px-5 py-4">
        <p className="mb-2 font-mono text-[10px] uppercase tracking-[0.18em] text-stone-400">
          Active Voice Pipeline
        </p>
        <div className="grid grid-cols-2 gap-2 rounded-xl bg-stone-900 p-1">
          <button
            type="button"
            onClick={() => onSwitchMode("native")}
            className={`rounded-lg px-3 py-2 text-left transition ${
              mode === "native"
                ? "bg-[#B08D57] text-[#141210]"
                : "text-stone-300 hover:bg-stone-800"
            }`}
          >
            <div className="font-mono text-[11px] font-semibold">Track A · Native</div>
            <div
              className={`text-[10px] ${
                mode === "native" ? "text-[#141210]/80" : "text-stone-400"
              }`}
            >
              gemini-4-live S2S
            </div>
          </button>
          <button
            type="button"
            onClick={() => onSwitchMode("cascaded")}
            className={`rounded-lg px-3 py-2 text-left transition ${
              mode === "cascaded"
                ? "bg-[#B08D57] text-[#141210]"
                : "text-stone-300 hover:bg-stone-800"
            }`}
          >
            <div className="font-mono text-[11px] font-semibold">Track B · Cascaded</div>
            <div
              className={`text-[10px] ${
                mode === "cascaded" ? "text-[#141210]/80" : "text-stone-400"
              }`}
            >
              Whisper → SLM/Flash → TTS
            </div>
          </button>
        </div>

        {/* Session KPIs */}
        <div className="mt-3 grid grid-cols-3 gap-2">
          <div className="rounded-lg border border-stone-800 bg-stone-900/70 p-2.5">
            <div className="text-[10px] text-stone-400">SLM Offload</div>
            <div className="mt-0.5 font-mono text-sm font-semibold text-[#B08D57]">
              {slmOffloadPct}%
            </div>
            <div className="text-[9px] text-stone-500">Gate &gt;= 60%</div>
          </div>
          <div className="rounded-lg border border-stone-800 bg-stone-900/70 p-2.5">
            <div className="text-[10px] text-stone-400">Avg TTFA</div>
            <div className="mt-0.5 font-mono text-sm font-semibold text-stone-100">
              {avgTtfa} ms
            </div>
            <div className="text-[9px] text-stone-500">
              Gate &lt;= {mode === "native" ? "800" : "1200"}ms
            </div>
          </div>
          <div className="rounded-lg border border-stone-800 bg-stone-900/70 p-2.5">
            <div className="text-[10px] text-stone-400">Escalations</div>
            <div className="mt-0.5 font-mono text-sm font-semibold text-amber-300">
              {escalationCount}
            </div>
            <div className="text-[9px] text-stone-500">0% FN Gate</div>
          </div>
        </div>
      </div>

      {/* Live Per-Turn Telemetry Feed */}
      <div className="flex-1 overflow-y-auto px-5 py-4">
        <p className="mb-3 font-mono text-[10px] uppercase tracking-[0.18em] text-stone-400">
          Live Turn Telemetry ({telemetryFeed.length})
        </p>

        {telemetryFeed.length === 0 ? (
          <div className="rounded-xl border border-dashed border-stone-800 p-5 text-center text-xs text-stone-500">
            Send a voice or text inquiry in the Guest View to inspect live routing decisions,
            NetworkX ontology traversals, safety verdicts, and per-stage latencies.
          </div>
        ) : (
          <div className="flex flex-col gap-3">
            {telemetryFeed.map((turn) => (
              <div
                key={turn.turn_id}
                className="rounded-xl border border-stone-800 bg-stone-900/80 p-3.5 text-xs"
              >
                {/* Top row: Mode + Router Target + Language */}
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <Cpu className="h-3.5 w-3.5 text-[#B08D57]" />
                    <span className="font-mono text-[11px] font-semibold text-stone-100">
                      {turn.router_target}
                    </span>
                    <span className="rounded bg-stone-800 px-1.5 py-0.5 font-mono text-[10px] text-stone-300">
                      {turn.mode}
                    </span>
                  </div>
                  <span className="rounded bg-stone-800 px-1.5 py-0.5 font-mono text-[10px] uppercase text-stone-300">
                    {turn.language} · {turn.outlet_id}
                  </span>
                </div>

                {turn.routing_reason && (
                  <p className="mt-1.5 text-[11px] text-stone-400">{turn.routing_reason}</p>
                )}

                {/* Safety Gate Verdict */}
                <div className="mt-2.5 flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1 text-[10px] uppercase tracking-wider text-stone-400">
                    {turn.escalate_to_host ? (
                      <ShieldAlert className="h-3.5 w-3.5 text-amber-400" />
                    ) : (
                      <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
                    )}
                    Safety Gate
                  </span>
                  <span
                    className={`rounded-full border px-2 py-0.5 font-mono text-[10px] ${verdictBadgeClass(
                      turn.safety_verdict
                    )}`}
                  >
                    {turn.safety_verdict}
                  </span>
                </div>

                {/* Ontology Graph Path Traversed */}
                {turn.ontology_nodes_visited.length > 0 && (
                  <div className="mt-2.5 rounded-lg border border-stone-800 bg-[#0E0D0B] p-2.5">
                    <div className="mb-1 flex items-center gap-1 font-mono text-[10px] text-[#B08D57]">
                      <GitBranch className="h-3 w-3" />
                      Ontology Nodes ({turn.ontology_nodes_visited.length})
                    </div>
                    <div className="flex flex-wrap gap-1">
                      {turn.ontology_nodes_visited.slice(0, 8).map((node) => (
                        <span
                          key={node}
                          className="rounded bg-stone-800/90 px-1.5 py-0.5 font-mono text-[10px] text-stone-300"
                        >
                          {node}
                        </span>
                      ))}
                      {turn.ontology_nodes_visited.length > 8 && (
                        <span className="px-1 font-mono text-[10px] text-stone-500">
                          +{turn.ontology_nodes_visited.length - 8} more
                        </span>
                      )}
                    </div>
                  </div>
                )}

                {/* Per-Turn Latency Breakdown */}
                <div className="mt-2.5 border-t border-stone-800 pt-2">
                  <div className="mb-1.5 flex items-center justify-between text-[10px] text-stone-400">
                    <span className="inline-flex items-center gap-1">
                      <Timer className="h-3 w-3 text-[#B08D57]" />
                      Latency Breakdown
                    </span>
                    <span className="font-mono font-semibold text-stone-200">
                      TTFA {turn.ttfa_ms.toFixed(1)} ms
                    </span>
                  </div>
                  <div className="grid grid-cols-5 gap-1 text-center font-mono text-[9px]">
                    <div className="rounded bg-stone-950 px-1 py-1">
                      <div className="text-stone-500">STT</div>
                      <div className="text-stone-200">{turn.latency.stt_ms.toFixed(0)}</div>
                    </div>
                    <div className="rounded bg-stone-950 px-1 py-1">
                      <div className="text-stone-500">Route</div>
                      <div className="text-stone-200">{turn.latency.routing_ms.toFixed(0)}</div>
                    </div>
                    <div className="rounded bg-stone-950 px-1 py-1">
                      <div className="text-stone-500">Tool</div>
                      <div className="text-stone-200">{turn.latency.tool_ms.toFixed(0)}</div>
                    </div>
                    <div className="rounded bg-stone-950 px-1 py-1">
                      <div className="text-stone-500">LLM</div>
                      <div className="text-stone-200">{turn.latency.llm_ms.toFixed(0)}</div>
                    </div>
                    <div className="rounded bg-stone-950 px-1 py-1">
                      <div className="text-stone-500">TTS</div>
                      <div className="text-stone-200">{turn.latency.tts_ms.toFixed(0)}</div>
                    </div>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </aside>
  );
};
