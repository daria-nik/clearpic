# ClearPic Database

База данных PostgreSQL для мониторинга СМИ и оценки compliance-рисков компаний и персон.

---

## Описание

ClearPic DataBase — это слой хранения данных для системы автоматического мониторинга новостей с целью выявления репутационных и compliance-рисков.

**Что хранится:**
- Новостные статьи из открытых источников
- Извлечённые сущности (персоны и организации)
- События (санкции, суды, назначения, отставки)
- Сигналы compliance-рисков с обоснованиями

---

## Быстрый старт

### Требования
- Docker
- Docker Compose

### Запуск
```bash
docker compose up -d
```

### Подключение
```bash
docker exec -it clearpic-postgres psql -U clearpic_user -d clearpic
```

### Проверка
```sql
\dt  -- Список таблиц
```

---

## Структура базы данных

### Основные таблицы

| Таблица | Описание |
|---------|----------|
| **sources** | Источники СМИ (APA, Trend, Report и т.д.) |
| **articles** | Новостные статьи с полнотекстовым поиском |
| **entities** | Канонические сущности (персоны и организации) |
| **entity_aliases** | Варианты написания имён и названий |
| **article_entity_mentions** | Упоминания сущностей в статьях (NER) |
| **events** | Структурированные события |
| **event_entities** | Участники событий |
| **risk_signals** | Сигналы compliance-рисков |

### Схема связей

```
sources → articles → article_entity_mentions → entities
                  ↓                               ↓
              events ← event_entities             ↓
                  ↓                               ↓
              risk_signals ←────────────────────┘
```

---

## Нормализация сущностей

**Принцип:** Одна реальная персона/организация = одна запись в `entities`

**Пример:**

| Таблица | Данные |
|---------|--------|
| `entities` | `PERSON: Vasiliy Ivanov` |
| `entity_aliases` | • Василий Иванов<br>• Вася Иванов<br>• В. Иванов<br>• Vasily Ivanov |

Это позволяет корректно агрегировать упоминания одной персоны в разных источниках и языках.

---

## Полнотекстовый поиск

В таблице `articles` используется поле `search_tsv` (tsvector) с GIN-индексом.

**Пример поиска:**
```sql
SELECT id, title
FROM articles
WHERE search_tsv @@ plainto_tsquery('simple', 'SOCAR');
```

Конфигурация `simple` поддерживает мультиязычные тексты (азербайджанский, русский, английский).

---

## Модель compliance-рисков

Каждый сигнал в `risk_signals` содержит:
- **Тип риска** (SANCTIONS, CORRUPTION, FRAUD и т.д.)
- **Связь со статьёй** — источник информации
- **Связь с сущностью/событием** — о ком/чём риск
- **Обоснование** (evidence) — текстовое объяснение
- **Оценка** (score) — числовое значение риска

**Объяснимость:** всегда можно проследить, из какой статьи и по какому основанию сформирован риск.

---

## Примеры запросов

### Все статьи с упоминанием компании
```sql
SELECT DISTINCT a.id, a.title, a.published_at
FROM articles a
JOIN article_entity_mentions m ON m.article_id = a.id
JOIN entities e ON e.id = m.entity_id
WHERE e.entity_type = 'ORG'
  AND e.canonical_name = 'SOCAR'
ORDER BY a.published_at DESC;
```

### Compliance-риски по контрагенту
```sql
SELECT 
    rs.risk_type,
    rs.score,
    rs.evidence,
    a.title,
    a.published_at
FROM risk_signals rs
JOIN articles a ON a.id = rs.article_id
JOIN entities e ON e.id = rs.entity_id
WHERE e.canonical_name = 'SOCAR'
ORDER BY rs.score DESC;
```

### Частота упоминаний сущности по месяцам
```sql
SELECT 
    DATE_TRUNC('month', a.published_at) as month,
    COUNT(*) as mentions
FROM article_entity_mentions m
JOIN articles a ON a.id = m.article_id
WHERE m.entity_id = 123
GROUP BY month
ORDER BY month DESC;
```

---

## Контроль качества данных

### ENUM-типы для критичных полей

**Типы сущностей:**
- `PERSON` — физическое лицо
- `ORG` — организация

**Типы рисков:**
- `SANCTIONS` — санкции
- `CORRUPTION` — коррупция
- `FRAUD` — мошенничество
- `COURT_CASE` — судебное дело
- `BANKRUPTCY` — банкротство
- `CRIME_LINK` — связь с криминалом

Использование ENUM предотвращает появление некорректных значений.

### Внешние ключи
Все связи между таблицами реализованы через внешние ключи с правилами каскадного удаления.

---

## Структура репозитория

```
clearpic-db/
├── docker-compose.yml    # Конфигурация PostgreSQL
├── db/
│   └── init.sql         # Схема базы данных (DDL)
├── README.md            # Документация
└── .gitignore
```

---

## Технологический стек

- **PostgreSQL 15**
- **Docker / Docker Compose**
- **Full-Text Search** (tsvector + GIN)
- **Schema-first design**

---

## Принципы проектирования

1. **Schema-first подход** — схема базы данных как контракт
2. **Объяснимость** — каждый риск имеет источник и обоснование
3. **Строгая типизация** — ENUM для критичных полей
4. **Разделение ответственности** — чёткие границы между слоями

---

## Ответственность компонентов

| Компонент | Заполняет таблицы |
|-----------|-------------------|
| **Парсер новостей** | `sources`, `articles` |
| **NER / NLP** | `entities`, `entity_aliases`, `article_entity_mentions`, `events`, `event_entities` |
| **Rules / LLM** | `risk_signals` |

**Примечание:** NER и LLM не пишут напрямую в БД — только через backend API.

---

## Полезные команды

### Docker
```bash
# Запуск
docker compose up -d

# Остановка
docker compose down

# Просмотр логов
docker compose logs -f

# Подключение к БД
docker exec -it clearpic-postgres psql -U clearpic_user -d clearpic
```

### PostgreSQL
```sql
-- Список таблиц
\dt

-- Структура таблицы
\d table_name

-- Список индексов
\di

-- Выход
\q
```

