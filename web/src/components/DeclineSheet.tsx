import { useState } from "react";
import { BottomSheet } from "../lib/sheet";
import { REASON_TEXT } from "./labels";

const REASONS = ["sick", "family", "transport", "other"] as const;

export function DeclineSheet({ open, busy, onClose, onSubmit }: { open: boolean; busy?: boolean; onClose: () => void; onSubmit: (reason: string, comment: string) => void }) {
  const [reason, setReason] = useState<string>("sick");
  const [comment, setComment] = useState("");
  return (
    <BottomSheet open={open} title="Не смогу выйти" onClose={onClose}>
      <p className="meta">Командир узнает сразу, место увидят коллеги в «Заменах», и замену начнём искать без вас. Передумаете — вернуться можно, пока место свободно.</p>
      <div className="reasons">
        {REASONS.map((r) => (
          <button key={r} type="button" className={r === reason ? "active" : ""} onClick={() => setReason(r)}>
            {REASON_TEXT[r]}
          </button>
        ))}
      </div>
      <label>
        Комментарий, если нужно
        <textarea rows={2} maxLength={500} value={comment} onChange={(e) => setComment(e.target.value)} placeholder="например: температура, врач в 10:00" />
      </label>
      <div className="row" style={{ marginTop: 12 }}>
        <button className="danger" style={{ flex: 1 }} disabled={busy} onClick={() => onSubmit(reason, comment)}>Подтвердить отказ</button>
        <button className="ghost" onClick={onClose}>Отмена</button>
      </div>
    </BottomSheet>
  );
}
