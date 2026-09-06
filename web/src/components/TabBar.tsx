import { useEffect, useRef, useState, type ComponentType, type CSSProperties, type SVGProps } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { BottomSheet } from "../lib/sheet";
import { Dots } from "../lib/icons";

export interface TabItem {
  to: string;
  label: string;
  icon: ComponentType<SVGProps<SVGSVGElement>>;
  end?: boolean;
  badge?: number;
}

const PRIMARY = 4; // на узком экране: четыре раздела и «Ещё»; до пяти разделов панель показывает целиком

/** Нижняя панель разделов, одна на все кабинеты; на узком экране лишние разделы уходят в шторку «Ещё». */
export function TabBar({ items, context }: { items: TabItem[]; context?: string }) {
  const [more, setMore] = useState(false);
  const location = useLocation();
  const nav = useRef<HTMLElement>(null);
  useEffect(() => {
    // отступ контента под панель считается от её настоящей высоты: подписи переносятся, safe-area разная
    const el = nav.current;
    if (!el || !("ResizeObserver" in window)) return;
    const apply = () => document.documentElement.style.setProperty("--tabbar", `${el.offsetHeight}px`);
    apply();
    const observer = new ResizeObserver(apply);
    observer.observe(el);
    return () => { observer.disconnect(); document.documentElement.style.removeProperty("--tabbar"); };
  }, []);
  useEffect(() => {
    // на телефоне поле ввода поднимает клавиатуру: панель уходит, чтобы не перекрывать форму
    const narrow = () => window.matchMedia("(max-width: 699px)").matches;
    const isField = (el: EventTarget | null) => el instanceof HTMLElement && /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) && (el as HTMLInputElement).type !== "checkbox";
    const onIn = (e: FocusEvent) => { if (narrow() && isField(e.target)) document.body.classList.add("kb-open"); };
    const onOut = () => document.body.classList.remove("kb-open");
    document.addEventListener("focusin", onIn);
    document.addEventListener("focusout", onOut);
    return () => { document.removeEventListener("focusin", onIn); document.removeEventListener("focusout", onOut); document.body.classList.remove("kb-open"); };
  }, []);
  const overflow = items.length > PRIMARY + 1;
  const columns = overflow ? Math.min(items.length + 1, 10) : items.length;
  // число колонок по числу разделов: на узком экране при переполнении — четыре плюс «Ещё», иначе ровно столько, сколько разделов
  const layout = { "--cols": String(columns), "--cols-narrow": String(overflow ? PRIMARY + 1 : items.length) } as CSSProperties;
  const rest = overflow ? items.slice(PRIMARY) : [];
  const restActive = rest.some((i) => (i.end ? location.pathname === i.to : location.pathname.startsWith(i.to)));
  return (
    <>
      <nav ref={nav} className={`tabbar${items.length > 4 ? " wide" : ""}`} aria-label="Разделы" style={layout}>
        {items.map((i) => (
          <NavLink key={i.to} to={i.to} end={i.end} className={rest.includes(i) ? "extra" : ""}>
            <i.icon />
            <span>{i.label}</span>
            {i.badge ? <span className="dot">{i.badge > 9 ? "9+" : i.badge}</span> : null}
          </NavLink>
        ))}
        {overflow && (
          <button type="button" className={`more${restActive ? " active" : ""}`} onClick={() => setMore(true)} aria-label="Ещё разделы">
            <Dots />
            <span>Ещё</span>
          </button>
        )}
      </nav>
      <BottomSheet open={more} title="Разделы" onClose={() => setMore(false)}>
        {context && <div className="context">{context}</div>}
        <div className="reasons">
          {rest.map((i) => (
            <NavLink key={i.to} to={i.to} end={i.end} className="sheet-link" onClick={() => setMore(false)}>
              <i.icon /> {i.label}
              {i.badge ? <span className="pill bad" style={{ marginLeft: "auto" }}>{i.badge}</span> : null}
            </NavLink>
          ))}
        </div>
      </BottomSheet>
    </>
  );
}
