import { useState } from "react";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

interface Props {
  matrix: number[][];
}

export function Heatmap({ matrix }: Props) {
  const maxVal = Math.max(1, ...matrix.flat());
  const [selected, setSelected] = useState<{ day: string; hour: number; count: number } | null>(null);

  return (
    <div className="space-y-2.5">
      <div className="space-y-1">
        <div className="grid grid-cols-[28px_repeat(24,minmax(0,1fr))] gap-[2px] sm:gap-1 text-[9px] sm:text-[10px] font-mono text-zinc-500">
          <div />
          {Array.from({ length: 24 }, (_, h) => (
            <div key={h} className="text-center">
              {h % 6 === 0 ? `${h}h` : ""}
            </div>
          ))}
        </div>

        {DAYS.map((day, dIdx) => (
          <div
            key={day}
            className="grid grid-cols-[28px_repeat(24,minmax(0,1fr))] gap-[2px] sm:gap-1 items-center"
          >
            <span className="text-[10px] sm:text-xs font-medium text-zinc-400">{day}</span>
            {(matrix[dIdx] || Array(24).fill(0)).map((count, hIdx) => {
              const ratio = count / maxVal;
              const isSelected = selected?.day === day && selected?.hour === hIdx;
              const bg =
                count === 0
                  ? "bg-surface-800/80"
                  : ratio < 0.25
                  ? "bg-violet-950"
                  : ratio < 0.5
                  ? "bg-violet-800"
                  : ratio < 0.75
                  ? "bg-violet-500"
                  : "bg-amber-400";
              return (
                <button
                  key={hIdx}
                  type="button"
                  onClick={() => setSelected({ day, hour: hIdx, count })}
                  onMouseEnter={() => setSelected({ day, hour: hIdx, count })}
                  title={`${day} ${String(hIdx).padStart(2, "0")}:00 — ${count} plays`}
                  aria-label={`${day} ${hIdx}:00 — ${count} plays`}
                  className={`h-3.5 sm:h-4 rounded-[3px] ${bg} transition-opacity focus:outline-none ${
                    isSelected ? "ring-1 ring-white" : ""
                  }`}
                />
              );
            })}
          </div>
        ))}
      </div>

      <div className="flex items-center justify-between text-[11px] text-zinc-400 pt-1">
        <span className="font-mono tabular-nums">
          {selected
            ? `${selected.day} ${String(selected.hour).padStart(2, "0")}:00 — ${selected.count} plays`
            : "Tap or hover any cell"}
        </span>
        <div className="flex items-center gap-1">
          <span className="text-[10px] text-zinc-500 mr-1">Less</span>
          <span className="w-2.5 h-2.5 rounded-[2px] bg-surface-800/80" />
          <span className="w-2.5 h-2.5 rounded-[2px] bg-violet-950" />
          <span className="w-2.5 h-2.5 rounded-[2px] bg-violet-800" />
          <span className="w-2.5 h-2.5 rounded-[2px] bg-violet-500" />
          <span className="w-2.5 h-2.5 rounded-[2px] bg-amber-400" />
          <span className="text-[10px] text-zinc-500 ml-1">More</span>
        </div>
      </div>
    </div>
  );
}
