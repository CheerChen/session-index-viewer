import type { Session, SessionUsage } from "../types";
import { formatDuration, formatTokens } from "./format.ts";

/** Lifetime sum when adapters report cumulative in/out/cache. */
export function lifetimeTotal(u: SessionUsage): number {
  return (
    (u.input_tokens || 0) +
    (u.output_tokens || 0) +
    (u.cache_read_tokens || 0) +
    (u.cache_creation_tokens || 0)
  );
}

/** Cache hit rate among input-bound tokens; null if not meaningful. */
export function cacheHitRate(u: SessionUsage): number | null {
  const cacheRead = u.cache_read_tokens || 0;
  const totalInput = cacheRead + (u.input_tokens || 0) + (u.cache_creation_tokens || 0);
  return totalInput > 0 ? Math.round((cacheRead / totalInput) * 100) : null;
}

/** Grok records context occupancy, not a lifetime token breakdown. */
export function isContextOnlyUsage(source: string): boolean {
  return source === "grok";
}

export function contextSize(u: SessionUsage): number {
  return u.peak_context_tokens || 0;
}

export function contextLabel(u: SessionUsage | null, source: string): string | null {
  const tokens = u ? contextSize(u) : 0;
  return tokens > 0 ? `${formatTokens(tokens)} ${isContextOnlyUsage(source) ? "ctx" : "peak ctx"}` : null;
}

export function latestContext(u: SessionUsage) {
  const context = u.latest_context;
  if (!context || context.tokens < 0 || context.window <= 0) return null;
  return { ...context, percent: Math.round((context.tokens / context.window) * 100) };
}

/** Color bucket for a pressure percentage. */
export function pressureColor(pct: number): string {
  if (pct >= 85) return "var(--usage-pressure-high)";
  if (pct >= 60) return "var(--usage-pressure-mid)";
  return "var(--usage-pressure-low)";
}

export interface TokenMixPart {
  key: string;
  label: string;
  value: number;
  /** 0–100 share of lifetime total (or of context when size-only). */
  pct: number;
  color: string;
}

/** Parts for modal bars — percentages of lifetime total (not max item). */
export function tokenMixParts(
  u: SessionUsage,
  contextOnly: boolean,
): TokenMixPart[] {
  if (contextOnly) {
    const v = contextSize(u);
    return v > 0
      ? [
          {
            key: "ctx",
            label: "context",
            value: v,
            pct: 100,
            color: "var(--usage-ctx)",
          },
        ]
      : [];
  }
  const total = lifetimeTotal(u) || 1;
  const raw = [
    {
      key: "input",
      label: "input",
      value: u.input_tokens || 0,
      color: "var(--usage-input)",
    },
    {
      key: "output",
      label: "output",
      value: u.output_tokens || 0,
      color: "var(--usage-output)",
    },
    {
      key: "cache_read",
      label: "cache read",
      value: u.cache_read_tokens || 0,
      color: "var(--usage-cache-read)",
    },
    {
      key: "cache_write",
      label: "cache write",
      value: u.cache_creation_tokens || 0,
      color: "var(--usage-cache-write)",
    },
  ];
  return raw
    .filter((p) => p.value > 0)
    .map((p) => ({
      ...p,
      pct: Math.max((p.value / total) * 100, 0),
    }));
}

export interface UsageChipModel {
  primary: string;
  secondary: string;
  sizeOnly: boolean;
  /** Flat string for aria-label / legacy */
  line: string;
}

/** Structured chip copy: bold primary ctx, muted secondary meta. */
export function usageChipModel(
  usage: SessionUsage,
  source: string,
): UsageChipModel {
  const contextOnly = isContextOnlyUsage(source);
  const out = usage.output_tokens || 0;
  const tools = usage.tool_calls || 0;
  const turns = usage.user_turns || 0;

  const primary = contextLabel(usage, source) ?? "—";

  const sec: string[] = [];
  if (usage.token_scope === "branch") {
    sec.push(`${formatTokens(lifetimeTotal(usage))} branch tokens`);
  } else if (!contextOnly && out > 0) {
    sec.push(`${formatTokens(out)} out`);
  }
  if (tools > 0) sec.push(`${tools} tools`);
  if (turns > 0) sec.push(`${turns} turns`);

  const secondary = sec.join(" · ");
  const line = [primary, contextOnly ? "size only" : "", secondary]
    .filter(Boolean)
    .join(" · ");

  return {
    primary,
    secondary,
    sizeOnly: contextOnly,
    line: line || "—",
  };
}

/** @deprecated prefer usageChipModel */
export function usageLine(usage: SessionUsage, source: string): string {
  return usageChipModel(usage, source).line;
}

export function usageSemanticsNote(source: string, contextOnly: boolean): string {
  if (contextOnly || source === "grok") {
    return "Grok records context-window size (how full the prompt was), not a running bill of input/output tokens.";
  }
  if (source === "claude") {
    return "Claude sums each assistant turn’s usage. Cache read/write often dominate the lifetime total; Context is peak size for one turn.";
  }
  if (source === "codex") {
    return "Peak context is the largest recorded turn. The bar uses the last recorded turn and its own window.";
  }
  if (source === "devin") {
    return "Devin aggregates metrics from its session database (lifetime sums). Context is peak assistant input tokens.";
  }
  if (source === "pi") {
    return "Peak context includes inherited turns; branch token totals cover only requests made after the fork.";
  }
  if (source === "copilot") {
    return "Copilot CLI sums per-turn usage events from its session store. Context is the largest single-turn input tokens.";
  }
  if (source === "opencode") {
    return "opencode reports cumulative token sums per session. Context is the largest single assistant message total.";
  }
  return "Token fields are best-effort from on-disk metadata; adapters differ.";
}

/** Plain-text block for clipboard / Slack. */
export function usageCopyText(session: Session): string {
  const u = session.usage;
  if (!u) return "";
  const contextOnly = isContextOnlyUsage(session.source);
  const usageAvailable = !contextOnly && u.token_scope !== "unknown";
  const hit = usageAvailable ? cacheHitRate(u) : null;
  const ctx = contextSize(u);
  const latest = latestContext(u);
  const tokenValue = (value: number | null) => usageAvailable ? formatTokens(value || 0) : "n/a";
  const lines = [
    `source: ${session.source}`,
    `title: ${session.title || "(none)"}`,
    `model: ${u.model || "—"}`,
    `${contextOnly ? "context" : "peak context"}: ${ctx > 0 ? formatTokens(ctx) : "—"}`,
    ...(latest ? [`last recorded context: ${formatTokens(latest.tokens)} / ${formatTokens(latest.window)} (${latest.percent}%)`] : []),
    `output: ${tokenValue(u.output_tokens)}`,
    `input: ${tokenValue(u.input_tokens)}`,
    `cache read: ${tokenValue(u.cache_read_tokens)}`,
    `cache write: ${tokenValue(u.cache_creation_tokens)}`,
    `${u.token_scope === "branch" || u.token_scope === "unknown" ? "branch total" : "session total"}: ${tokenValue(lifetimeTotal(u))}`,
    `cumulative cache hit rate: ${hit === null ? "—" : hit + "%"}`,
    `tools: ${u.tool_calls || 0}`,
    `turns: ${u.user_turns || 0}`,
    `messages: ${u.messages || 0}`,
    `duration: ${formatDuration(u.duration_s || 0)}`,
    `session: ${session.session_id}`,
    `cwd: ${session.cwd}`,
  ];
  return lines.join("\n");
}

export function usageSummary(u: SessionUsage): string {
  return usageLine(u, "");
}

export function usageTooltip(u: SessionUsage): string {
  return usageLine(u, "");
}
