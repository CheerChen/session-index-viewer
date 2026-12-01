import type { SessionUsage } from "../types";
import { contextChipModel, pressureColor } from "../utils/usage";

interface UsageChipProps {
  usage: SessionUsage;
  source: string;
  onOpen: () => void;
}

// Context-status trigger: mini meter + occupancy when the window is known,
// otherwise the best known size. Details open in UsageModal.
export function UsageChip({ usage, source, onOpen }: UsageChipProps) {
  const chip = contextChipModel(usage, source);
  return (
    <button
      type="button"
      className="usage-chip"
      onClick={onOpen}
      title="Context status (u)"
      aria-label={`${chip.label}. Open details.`}
    >
      {chip.percent !== null && (
        <span className="usage-chip-meter" aria-hidden="true">
          <span
            style={{
              width: `${Math.min(100, chip.percent)}%`,
              background: pressureColor(chip.percent),
            }}
          />
        </span>
      )}
      <span className="usage-chip-primary">{chip.text}</span>
      <span className="usage-chip-affordance" aria-hidden="true">
        ›
      </span>
    </button>
  );
}
