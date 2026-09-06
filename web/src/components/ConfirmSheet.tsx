import { BottomSheet } from "../lib/sheet";

export function ConfirmSheet({ open, title, text, confirmLabel, danger, busy, onConfirm, onClose }: { open: boolean; title: string; text?: string; confirmLabel: string; danger?: boolean; busy?: boolean; onConfirm: () => void; onClose: () => void }) {
  return (
    <BottomSheet open={open} title={title} onClose={onClose}>
      {text && <p className="meta">{text}</p>}
      <button className={`lg block${danger ? " danger" : ""}`} disabled={busy} onClick={onConfirm}>{confirmLabel}</button>
      <button className="ghost block" style={{ marginTop: 6 }} onClick={onClose}>Отмена</button>
    </BottomSheet>
  );
}
