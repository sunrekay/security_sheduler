// Подсказки браузерной валидации по-русски. Браузер показывает их на языке своего интерфейса, а не страницы,
// поэтому текст подставляем сами через setCustomValidity в момент проверки (ADR 0016: ни слова техники и английского).
type Field = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;

export function validityMessage(el: Field): string {
  const v = el.validity;
  const input = el as HTMLInputElement;
  if (v.valueMissing) return el instanceof HTMLSelectElement ? "Выберите значение" : "Заполните это поле";
  if (v.rangeOverflow) return `Не больше ${input.max}`;
  if (v.rangeUnderflow) return `Не меньше ${input.min}`;
  if (v.stepMismatch) return "Введите целое число";
  if (v.badInput) return "Введите число";
  if (v.tooLong) return `Не длиннее ${input.maxLength} символов`;
  if (v.tooShort) return `Не короче ${input.minLength} символов`;
  if (v.typeMismatch) return input.type === "email" ? "Введите почту вида name@example.ru" : el.title || "Неверный формат";
  if (v.patternMismatch) return el.title || "Неверный формат";
  return "";
}

function isField(target: EventTarget | null): target is Field {
  return target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement || target instanceof HTMLSelectElement;
}

/** Один раз на документ: событие invalid не всплывает, поэтому слушаем в фазе перехвата; ввод снимает подсказку. */
export function installRussianValidation(root: Document = document): void {
  root.addEventListener("invalid", (event) => { if (isField(event.target)) event.target.setCustomValidity(validityMessage(event.target)); }, true);
  root.addEventListener("input", (event) => { if (isField(event.target)) event.target.setCustomValidity(""); }, true);
}
