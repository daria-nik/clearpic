CREATE TYPE entity_type_enum AS ENUM ('PERSON', 'ORG');
CREATE TYPE risk_type_enum AS ENUM (
  'SANCTIONS',
  'CORRUPTION',
  'FRAUD',
  'COURT_CASE',
  'BANKRUPTCY',
  'CRIME_LINK'
);

-- sources
CREATE TABLE sources (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    base_url TEXT,
    language TEXT,
    created_at TIMESTAMP DEFAULT now()
);

-- articles
CREATE TABLE articles (
    id SERIAL PRIMARY KEY,
    source_id INTEGER REFERENCES sources(id),
    url TEXT NOT NULL UNIQUE,
    title TEXT,
    raw_text TEXT,
    language TEXT,
    published_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT now()
);

-- entities: персоны и организации
CREATE TABLE entities (
    id SERIAL PRIMARY KEY,
    entity_type entity_type_enum NOT NULL,
    canonical_name TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT now(),
    UNIQUE (entity_type, canonical_name)
);

-- aliases: варианты написания имен
CREATE TABLE entity_aliases (
    id SERIAL PRIMARY KEY,
    entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    alias TEXT NOT NULL,
    language TEXT,
    source TEXT,
    created_at TIMESTAMP DEFAULT now(),
    UNIQUE (entity_id, alias)
);

-- связь статьи и сущностей (упоминания)
CREATE TABLE article_entity_mentions (
    id SERIAL PRIMARY KEY,
    article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    role TEXT,
    context_snippet TEXT,
    confidence REAL,
    created_at TIMESTAMP DEFAULT now(),
    UNIQUE (article_id, entity_id)
);

CREATE INDEX idx_article_entity_article
    ON article_entity_mentions(article_id);

CREATE INDEX idx_article_entity_entity
    ON article_entity_mentions(entity_id);


-- события (суды, санкции, назначения и т.д.)
CREATE TABLE events (
    id SERIAL PRIMARY KEY,
    event_type TEXT NOT NULL,
    description TEXT,
    event_date DATE,
    location TEXT,
    confidence REAL,
    created_at TIMESTAMP DEFAULT now()
);

-- связь статья ↔ событие
CREATE TABLE article_events (
    article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    PRIMARY KEY (article_id, event_id)
);

-- участники события
CREATE TABLE event_entities (
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    event_role TEXT,
    PRIMARY KEY (event_id, entity_id)
);

CREATE INDEX idx_events_type
    ON events(event_type);

-- сигналы compliance-риска
CREATE TABLE risk_signals (
    id SERIAL PRIMARY KEY,
    risk_type risk_type_enum NOT NULL,
    score REAL NOT NULL,
    article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    event_id INTEGER REFERENCES events(id) ON DELETE SET NULL,
    entity_id INTEGER REFERENCES entities(id) ON DELETE SET NULL,
    evidence TEXT,
    created_at TIMESTAMP DEFAULT now()
);

CREATE INDEX idx_risk_signals_type
    ON risk_signals(risk_type);

CREATE INDEX idx_risk_signals_entity
    ON risk_signals(entity_id);

CREATE INDEX idx_risk_signals_article
    ON risk_signals(article_id);

-- полнотекстовый поиск по статьям
ALTER TABLE articles
ADD COLUMN search_tsv tsvector;

UPDATE articles
SET search_tsv =
    to_tsvector(
        'simple',
        coalesce(title, '') || ' ' || coalesce(raw_text, '')
    );

CREATE INDEX idx_articles_search_tsv
ON articles
USING GIN (search_tsv);

-- функция для обновления search_tsv
CREATE OR REPLACE FUNCTION articles_search_tsv_update()
RETURNS trigger AS $$
BEGIN
  NEW.search_tsv :=
    to_tsvector(
      'simple',
      coalesce(NEW.title, '') || ' ' || coalesce(NEW.raw_text, '')
    );
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- триггер
CREATE TRIGGER trg_articles_search_tsv
BEFORE INSERT OR UPDATE ON articles
FOR EACH ROW
EXECUTE FUNCTION articles_search_tsv_update();
