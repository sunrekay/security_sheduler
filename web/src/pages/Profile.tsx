import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ROLE_LABEL, type ApiError, type Me } from "../lib/api";
import { logout } from "../lib/auth";
import { useToast } from "../lib/toast";
import { initials } from "../lib/format";
import { Chat, Download, Logout, Mail } from "../lib/icons";

export default function Profile({ me }: { me: Me }) {
  const toast = useToast();
  const queryClient = useQueryClient();
  const profile = useQuery({ queryKey: ["me"], queryFn: () => api.get<Me>("/me"), initialData: me });
  const email = profile.data.channels.find((c) => c.kind === "email" && c.is_active);
  const [address, setAddress] = useState(email?.address ?? "");
  const setEmail = useMutation({
    mutationFn: () => api.put("/me/channels/email", { address }),
    onSuccess: () => { toast("ok", "Почта сохранена"); queryClient.invalidateQueries({ queryKey: ["me"] }); },
    onError: (e: ApiError) => toast("bad", e.message),
  });
  const removeEmail = useMutation({
    mutationFn: () => api.del("/me/channels/email"),
    onSuccess: () => { setAddress(""); toast("info", "Почта отключена"); queryClient.invalidateQueries({ queryKey: ["me"] }); },
  });
  const standalone = window.matchMedia("(display-mode: standalone)").matches;
  return (
    <>
      <div className="card" style={{ display: "flex", gap: 14, alignItems: "center" }}>
        <div className="avatar lg">{initials(profile.data.full_name)}</div>
        <div>
          <div style={{ fontWeight: 800, fontSize: 18 }}>{profile.data.full_name}</div>
          <div className="meta">{ROLE_LABEL[profile.data.role]} · {profile.data.organization_name}</div>
          {profile.data.login && <div className="meta">логин {profile.data.organization_slug}.{profile.data.login}</div>}
        </div>
      </div>

      <h2>Как с вами связываться</h2>
      <div className="card">
        <div className="row"><Mail /><strong>Почта</strong>{email && <span className="pill ok">подключена</span>}</div>
        <p className="meta">Сюда придут подтверждения смен и открытые места, если вы не в приложении.</p>
        <div className="stack">
          <input type="email" placeholder="you@example.ru" value={address} onChange={(e) => setAddress(e.target.value)} />
          <div className="row">
            <button disabled={!address || setEmail.isPending} onClick={() => setEmail.mutate()}>Сохранить</button>
            {email && <button className="ghost" onClick={() => removeEmail.mutate()}>Отключить</button>}
          </div>
        </div>
      </div>
      <div className="card" style={{ opacity: .75 }}>
        <div className="row"><Chat /><strong>Telegram и MAX</strong><span className="pill">скоро</span></div>
        <p className="meta" style={{ margin: 0 }}>Уведомления в мессенджер появятся в следующей версии; пока лента и почта.</p>
      </div>

      {!standalone && (
        <div className="card">
          <div className="row"><Download /><strong>Установить как приложение</strong></div>
          <p className="meta" style={{ margin: 0 }}>В браузере телефона: «Поделиться» → «На экран Домой» (iPhone) или меню → «Установить приложение» (Android). Работает как обычное приложение, без магазинов.</p>
        </div>
      )}

      <button className="ghost block" style={{ marginTop: 8 }} onClick={() => void logout()}><Logout /> Выйти</button>
    </>
  );
}
