# Ключевые потоки сервиса shifts

Статус: DRAFT · Владелец: @vkorostylev · Обновлено: 2026-09-06 · Ревью каждые: 180 дней

Читатель — разработчик и ревьюер. Три потока, где важен порядок действий между процессами и
внешними системами. Диаграммы дополняют текст [outreach.md](outreach.md) и [staffing.md](staffing.md),
контрактом не являются. Этапы `messenger` и `voice` на рисунках 1 и 2 — целевое поведение, каналы
приходят с B-3, B-4 (ADR 0011); в первой версии поиск живёт на доске, подтверждение — в ленте.

## Этапы поиска замены

```mermaid
sequenceDiagram
  participant K as Командир
  participant A as shifts-api
  participant P as PostgreSQL
  participant W as shifts-worker
  participant M as Мессенджер
  participant V as Телефония
  participant G as Кандидат
  K->>A: POST /seats/{id}/absence
  A->>P: версия open, search(active), outbox search.opened
  W->>P: кандидаты и ранги, offers(messenger), notifications
  W->>M: предложения с кнопками
  M->>G: «Выйду» / «Не смогу»
  G->>M: «Выйду»
  M->>A: вебхук callback
  A->>P: lock employee, lock seat, версия planned, search filled, outbox
  W->>M: остальным «место уже закрыто»
  Note over W,V: таймаут этапа messenger без принятия
  W->>V: звонок кандидату по рангу, сценарий offer
  V->>A: вебхук dtmf=1
  A->>P: lock, версия planned, search filled
  Note over W: кандидаты исчерпаны или cutoff
  W->>P: search escalated, версия escalated, outbox escalation
  W->>M: командиру и администраторам сводка
```

Рисунок 1. Этапы поиска. Цель: показать, что назначение делает только `shifts-api` под
блокировкой, а worker лишь рассылает и звонит.

## Подтверждение перед сменой

```mermaid
sequenceDiagram
  participant W as shifts-worker
  participant P as PostgreSQL
  participant M as Мессенджер
  participant V as Телефония
  participant G as Сотрудник
  participant A as shifts-api
  W->>P: outbox confirmation.due, версия всё ещё текущая
  alt есть активный мессенджер (B-3)
    W->>M: вопрос с кнопками «Выйду» и «Не смогу»
    M->>G: сообщение
    G->>M: «Не смогу»
    M->>A: вебхук callback
  else есть логин
    W->>P: уведомление inapp в статусе sent
    G->>A: POST /seats/{id}/decline из ленты
  else только телефон (B-4)
    W->>V: звонок, сценарий confirmation
    V->>G: выходите — 1, не сможете — 2
    G->>V: клавиша 2
    V->>A: вебхук dtmf=2
  end
  A->>P: absence, версия open, search если в горизонте, outbox
  Note over W,P: нет ответа — повтор через confirmation_retry_hours, затем confirmation.deadline и unconfirmed_action
```

Рисунок 2. Подтверждение. Цель: показать, что канал выбирается по правилу матрицы
[channels.md](channels.md), а ответ «не смогу» любым каналом без участия командира открывает место и
запускает поиск.

Отказ обратим (ADR 0015): пока место свободно, `GET /seats/mine` возвращает его с полем `absence`, а возврат —
`POST /seats/{id}/book` текущей версии, закрывающий активный поиск с `close_reason = booked`. Занял другой —
место уходит из списка отказавшегося.

## Гонка принятия

```mermaid
sequenceDiagram
  participant G1 as Сотрудник 1
  participant G2 as Сотрудник 2
  participant A as shifts-api
  participant P as PostgreSQL
  par два принятия одновременно
    G1->>A: POST /seats/{id}/book, base_version_no 3
    G2->>A: POST /seats/{id}/book, base_version_no 3
  end
  A->>P: BEGIN, SELECT employees FOR UPDATE (сотрудник 1), SELECT seats FOR UPDATE
  A->>P: статус searching, фильтры и правила пройдены, INSERT seat_versions v4 planned, UPDATE seats.current_*, outbox search.filled, COMMIT
  A-->>G1: 200, версия 4
  A->>P: BEGIN, SELECT employees FOR UPDATE (сотрудник 2), SELECT seats FOR UPDATE ждёт блокировку
  P-->>A: current_status planned, current_version_no 4
  A-->>G2: 409 SEAT_TAKEN
```

Рисунок 3. Гонка принятия. Цель: показать порядок блокировок «сотрудник, затем место» и то, что
проигравший получает `SEAT_TAKEN`, а не второй эффект.
