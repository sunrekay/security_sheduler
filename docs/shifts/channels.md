# Каналы: порты, адаптеры, вебхуки

Статус: DRAFT · Владелец: @vkorostylev · Обновлено: 2026-09-06 · Ревью каждые: 180 дней

Читатель — разработчик адаптера канала. Узнает порты, DTO, доменные исключения, правила подлинности вебхуков и
роль адаптера `fake`. Границы: тексты сценариев и логика этапов — [outreach.md](outreach.md), таблицы
`notifications`, `calls`, `webhook_events` — [data-model.md](data-model.md).

Первая версия использует ленту `inapp` и почту (ADR 0011); адаптеры Telegram, MAX и телефонии —
бэклог B-3, B-4, их порты и DTO зафиксированы ниже заранее.

## Лента `inapp`

Встроенный канал без внешнего провайдера: уведомление с `channel = inapp` получает статус `sent` при
создании и `delivered`, когда `web` забирает его `GET /me/notifications`; прочтение —
`POST /me/notifications/{id}/read`. Канал доступен сотруднику с логином и используется для
подтверждений, эскалаций, `unconfirmed`, `schedule_conflict` и `seat_assigned`.

## Виды уведомлений и каналы

Вид уведомления (`notification.kind`) ортогонален каналу: текст собирается в домене по паре «вид,
канал» и отдаётся адаптеру готовым `OutboundMessage` или `IvrScript`. Матрица ниже — единственное
место, где задано, какой вид в какой канал может уходить; вид, не разрешённый для канала, не создаёт
`notifications`.

| Вид | Получатель | `inapp` | `telegram`, `max` (B-3) | `email` | `voice` (B-4) |
|---|---|:--:|:--:|:--:|:--:|
| `confirmation` | сотрудник места | ✓ | ✓ | — | ✓ |
| `offer` | кандидат | — | ✓ | — | ✓ |
| `offer_closed` | кандидат без ответа | — | ✓ | — | — |
| `seat_assigned` | назначенный сотрудник | ✓ | ✓ | — | — |
| `escalation` | командир ресурса, администраторы | ✓ | ✓ | ✓ | — |
| `unconfirmed` | командир ресурса | ✓ | ✓ | ✓ | — |
| `schedule_conflict` | администраторы | ✓ | — | ✓ | — |
| `digest` | владелец, администраторы | ✓ | — | ✓ | — |

Выбор канала:

- Виды для сотрудника (`confirmation`, `offer`, `seat_assigned`) уходят по одному каналу, первому
  доступному: активный мессенджер с наименьшим `priority`, иначе лента `inapp` при логине, иначе `voice`
  при `phone` и `voice_enabled = true`, если вид разрешён для `voice`. `offer_closed` уходит тем же
  каналом, что и `offer`.
- Виды для ролей (`escalation`, `unconfirmed`, `schedule_conflict`, `digest`) уходят во все разрешённые
  каналы получателя одновременно: `inapp` при логине, `email` при активном канале, мессенджер при
  наличии.
- Сотрудник без единого доступного канала для вида — уведомление не создаётся, для поиска действует
  фильтр `F_UNREACHABLE` ([labor-rules.md](labor-rules.md)).

## Порты

Сервисный слой видит только порты; адаптеры выбираются в composition по значениям
`channel_kind` и `voice_provider` через реестр `Enum → builder`, SDK импортируется лениво.
Адаптер переводит ошибки SDK в доменные: `ChannelUnavailable` — повтор через outbox;
`ChannelRejected` — без повтора (бот заблокирован, адрес неверен). `parse_*` — чистые функции без сети; подлинность вебхука проверяют они (раздел «Подлинность
вебхуков»). DTO —
frozen-модели без полей провайдера. Адаптер `fake` — in-memory, детерминированный, используется
в integration и e2e; каждый адаптер проходит contract-набор порта (I15).

```python
class MessengerPort(Protocol):
    async def send(self, address: str, message: OutboundMessage) -> ProviderRef: ...
    def parse_update(self, raw: bytes, headers: Mapping[str, str]) -> InboundEvent | None: ...

class VoicePort(Protocol):
    async def start_call(self, phone: str, script: IvrScript) -> ProviderRef: ...
    def parse_event(self, raw: bytes, headers: Mapping[str, str]) -> CallEvent: ...
    def reply(self, decision: IvrDecision) -> bytes: ...

class EmailPort(Protocol):
    async def send(self, address: str, subject: str, text: str, html: str | None = None) -> ProviderRef: ...
```

| DTO | Поля |
|---|---|
| `OutboundMessage` | `text: str` ≤ 4000; `buttons: list[Button]` ≤ 4; `silent: bool` |
| `Button` | `label: str` ≤ 40; `action ∈ {offer_accept, offer_decline, confirm_yes, confirm_no}`; `target_id: uuid` — `offer_id` или `confirmation_id` |
| `InboundEvent` | `provider_event_id: str`; `address: str`; `kind ∈ {button, link_code, text}`; `action`, `target_id` при `button`; `code` при `link_code` |
| `IvrScript` | `kind: ivr_script`; `params` — ключи из `template_params`; `ring_seconds: int`; `target_id: uuid` |
| `CallEvent` | `provider_call_id`; `provider_event_id`; `kind ∈ {answered, dtmf, finished}`; `digit ∈ {1, 2, other}` при `dtmf`; `end_reason`, `duration_seconds`, `cost_kopecks` при `finished` |
| `IvrDecision` | `say ∈ {accepted, declined, already_closed, repeat, goodbye}`; `hangup: bool` |
| `ProviderRef` | `provider: str`; `external_id: str` |

`InboundEvent` с `kind = text` не обрабатывается: бот отвечает подсказкой, событие пишется в
`webhook_events` и закрывается.

## Подлинность вебхуков

Telegram — заголовок `X-Telegram-Bot-Api-Secret-Token` равен секрету из конфига. MAX — заголовок с
секретом по документации Bot API MAX. Телефония — HMAC-подпись тела или список адресов на edge, зависит
от провайдера, выбор которого — бэклог B-4 ([PLAN.md](../../PLAN.md)). Проверка живёт
в `parse_*`; провал — `WebhookUnauthorized` → `401 WEBHOOK_UNAUTHORIZED`, тело не обрабатывается.
Дедупликация — `webhook_events` по `(provider, provider_event_id)`: повтор даёт `200` без эффекта.

## Привязка мессенджера

С B-3. Сотрудник с логином запрашивает код `POST /me/channels/link-code` (шесть цифр, 15 минут) и отправляет его
боту командой `/start <код>` или сообщением. Адаптер отдаёт `InboundEvent(kind=link_code)`, сервис
создаёт `employee_channels` и отвечает подтверждением. Бот принимает не больше 5 неверных кодов в час с
одного чата, дальше молчит до конца часа.
