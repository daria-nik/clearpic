# ClearPic — База данных для мониторинга СМИ и compliance-рисков

Автоматический анализ новостей для выявления репутационных и compliance-рисков компаний и персон.

---

## Быстрый старт (3 команды)

```bash
# 1. Развернуть базу данных

### Требования
- Docker
- Docker Compose

### Запуск
```bash
docker compose up -d
```
В процессе запуска:
- создаётся база данных clearpic;
- применяется SQL-схема (init.sql);
- поднимается PostgreSQL с сохранением данных в volume.

### Подключение
```bash
docker exec -it clearpic-postgres psql -U clearpic_user -d clearpic


# 2. Импортировать данные из JSON
python import_json_to_db.py <FILENAME.json>

# 3. Извлечь события и риски
python extract_events.py
python generate_risk_signals.py
```

**Готово!** База данных заполнена и риски рассчитаны.

---

## Что внутри

### База данных (9 таблиц)

| Таблица | Описание |
|---------|----------|
| **sources** | Источники СМИ (APA, Trend, etc) |
| **articles** | Новостные статьи с полнотекстовым поиском |
| **entities** | Сущности (персоны, организации, локации) |
| **entity_aliases** | Варианты написания имён |
| **article_entity_mentions** | Упоминания сущностей в статьях |
| **events** | События (суды, коррупция, санкции) |
| **article_events** | Связь статей и событий |
| **event_entities** | Участники событий |
| **risk_signals** | Сигналы compliance-рисков |

### Скрипты

| Скрипт | Что делает |
|--------|------------|
| **import_json_to_db.py** | Импорт статей и сущностей из JSON |
| **extract_events.py** | Извлечение событий по ключевым словам |
| **generate_risk_signals.py** | Генерация сигналов рисков |

---

## Установка

### Требования
- PostgreSQL 12+
- Python 3.7+

### 1. Установить зависимости

```bash
pip install psycopg2-binary python-dateutil
```

### 2. Создать базу данных

```bash
# Создать БД
createdb clearpic

# Применить схему
psql -d clearpic -f init.sql
```

### 3. Настроить подключение

В каждом скрипте укажите параметры БД:

```python
DB_CONFIG = {
    'host': 'localhost',
    'port': 55432,
    'database': 'clearpic',
    'user': 'clearpic_user',
    'password': 'clearpic_pass'    
}
```

---

## Pipeline обработки данных

### Шаг 1: Импорт из JSON

```bash
python import_json_to_db.py <FILENAME.json>
```

**Что происходит:**
- Создаёт источники (sources)
- Вставляет статьи (articles)
- Извлекает сущности из JSON (organisations, persons, locations)
- Создаёт упоминания (article_entity_mentions)

**Результат:**
```
✓ Sources created:      1
✓ Articles inserted:    10
✓ Entities created:     45
✓ Mentions inserted:    98
```

---

### Шаг 2: Извлечение событий

```bash
python extract_events.py
```

**Что происходит:**
- Анализирует тексты статей
- Ищет ключевые слова (məhkəmə, korrupsiya, sanksiya, etc)
- Создаёт события (events)
- Связывает события со статьями и сущностями

**Типы событий:**
- `court_case` — судебные дела
- `corruption` — коррупция
- `sanctions` — санкции
- `fraud` — мошенничество
- `bankruptcy` — банкротство
- `crime` — преступления
- `appointment` — назначения
- `dismissal` — увольнения

**Результат:**
```
✓ Articles processed:   10
✓ Events created:       15
✓ Entity-Event links:   42
```

---

### Шаг 3: Генерация рисков

```bash
python generate_risk_signals.py
```

**Что происходит:**
- Берёт события из БД
- Рассчитывает risk score (0-100)
- Создаёт risk signals для каждой сущности

**Формула риска:**
```python
risk_score = base_score × event.confidence + boost - reduction
```

**Типы рисков:**
- `CORRUPTION` (base: 85) — коррупция
- `SANCTIONS` (base: 90) — санкции
- `FRAUD` (base: 80) — мошенничество
- `COURT_CASE` (base: 60) — судебные дела
- `BANKRUPTCY` (base: 75) — банкротство
- `CRIME_LINK` (base: 70) — преступления

**Результат:**
```
Events processed:     12
Risk signals created: 34

Top Risk Entities:
1. Company X    (ORG)    | avg: 82.3 | max: 95
2. Person Y     (PERSON) | avg: 68.4 | max: 85
```

---

## Полезные SQL-запросы

### Топ-10 рисковых организаций

```sql
SELECT 
    e.canonical_name,
    COUNT(rs.id) as risk_count,
    AVG(rs.score) as avg_risk,
    MAX(rs.score) as max_risk
FROM entities e
JOIN risk_signals rs ON e.id = rs.entity_id
WHERE e.entity_type = 'ORG'
GROUP BY e.id, e.canonical_name
ORDER BY avg_risk DESC
LIMIT 10;
```

### Все риски по компании

```sql
SELECT 
    rs.risk_type,
    rs.score,
    a.title,
    a.published_at
FROM risk_signals rs
JOIN entities e ON rs.entity_id = e.id
JOIN articles a ON rs.article_id = a.id
WHERE e.canonical_name = 'SOCAR'
ORDER BY rs.score DESC;
```

### Полнотекстовый поиск

```sql
SELECT title, published_at
FROM articles
WHERE search_tsv @@ plainto_tsquery('simple', 'korrupsiya')
ORDER BY published_at DESC;
```

---

## Настройка

### Снизить порог уверенности

Если события не создают риски (confidence < 0.5):

```bash
python generate_risk_signals.py --min-confidence 0.2
```

### Добавить ключевые слова

Откройте `extract_events.py` и добавьте в нужный раздел:

```python
EVENT_PATTERNS = {
    'corruption': {
        'keywords': [
            r'\bkorrupsiya\b',
            r'\brüşvət\b',
            # Добавьте свои:
            r'\bваше_слово\b',
        ],
        'confidence_boost': ['korrupsiya', 'rüşvət']
    }
}
```

### Изменить base score рисков

Откройте `generate_risk_signals.py`:

```python
EVENT_TO_RISK_MAPPING = {
    'corruption': {
        'base_score': 90,  # Было 85, стало 90
    }
}
```

---

## Архитектура системы

```
┌──────────────┐
│  JSON файл   │  output_1.json
└──────┬───────┘
       │
       ↓ import_json_to_db.py
┌──────────────┐
│   sources    │  APA, Trend, Report
│   articles   │  Статьи + тексты
│   entities   │  Персоны, организации, локации
│   mentions   │  Кто где упомянут
└──────┬───────┘
       │
       ↓ extract_events.py
┌──────────────┐
│    events    │  Суды, коррупция, санкции
│ event_links  │  Статьи ↔ События ↔ Сущности
└──────┬───────┘
       │
       ↓ generate_risk_signals.py
┌──────────────┐
│ risk_signals │  Оценка рисков (0-100)
└──────────────┘
```

---

## Концепции

### Event confidence (0.0 - 1.0)

**Вопрос:** "Насколько уверены, что событие произошло?"

```python
confidence = (matches × 0.15) + (boost_words × 0.10)
```

- **0.9-1.0** — очень уверены (много ключевых слов)
- **0.5-0.7** — вероятно правда
- **0.2-0.4** — сомнительно

### Risk score (0-100)

**Вопрос:** "Насколько это опасно для бизнеса?"

```python
risk_score = base_score × confidence + boost - reduction
```

- **90-100** — критический риск (санкции)
- **70-89** — высокий риск (коррупция)
- **50-69** — средний риск
- **0-49** — низкий риск

### Нормализация сущностей

Одна реальная персона/организация = одна запись в `entities`:

```
entities:
  id=1, canonical_name="APA-Economics"

entity_aliases:
  entity_id=1, alias="APA-Economics"
  entity_id=1, alias="APA-Economics (Dövlət Statistika...)"
```

---

## Устранение проблем

### Нет событий

```bash
# Проверить, что статьи в БД
psql -d clearpic -c "SELECT COUNT(*) FROM articles;"

# Посмотреть список паттернов
python extract_events.py --show-patterns
```

### Низкая confidence

**Проблема:** События находятся, но confidence < 0.5

**Решение 1:** Снизить порог
```bash
python generate_risk_signals.py --min-confidence 0.2
```

**Решение 2:** Добавить больше ключевых слов в `extract_events.py`

### Риски не создаются

**Проблема:** `Events skipped: 10, Risks created: 0`

**Причина:** Confidence событий ниже порога (по умолчанию 0.5)

**Решение:**
```bash
python generate_risk_signals.py --min-confidence 0.2
```

---

## Структура файлов

```
clearpic/
├── init.sql                    # Схема БД
├── import_json_to_db.py        # Импорт из JSON
├── extract_events.py           # Извлечение событий
├── generate_risk_signals.py    # Генерация рисков
├── output_1.json               # Ваши данные
└── README.md                   # Этот файл
```

---

## Перезапуск pipeline

Если нужно начать заново:

```sql
-- Очистить все данные (структура останется)
TRUNCATE TABLE risk_signals CASCADE;
TRUNCATE TABLE event_entities CASCADE;
TRUNCATE TABLE article_events CASCADE;
TRUNCATE TABLE events CASCADE;
TRUNCATE TABLE article_entity_mentions CASCADE;
TRUNCATE TABLE entity_aliases CASCADE;
TRUNCATE TABLE entities CASCADE;
TRUNCATE TABLE articles CASCADE;
TRUNCATE TABLE sources CASCADE;
```

Затем запустить заново:

```bash
python import_json_to_db.py output_1.json
python extract_events.py
python generate_risk_signals.py
```

