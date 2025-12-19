-- Entity types (PERSON, ORG, LOCATION)
CREATE TYPE entity_type_enum AS ENUM ('PERSON', 'ORG', 'LOCATION');

-- Risk types for compliance signals
CREATE TYPE risk_type_enum AS ENUM (
  'SANCTIONS',
  'CORRUPTION',
  'FRAUD',
  'COURT_CASE',
  'BANKRUPTCY',
  'CRIME_LINK'
);

-- ============================================================================
-- TABLE: sources
-- ============================================================================
-- Media sources (APA, Trend, Report, etc.)

CREATE TABLE sources (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    base_url TEXT NOT NULL,
    language TEXT DEFAULT 'az',
    created_at TIMESTAMP DEFAULT now()
);

COMMENT ON TABLE sources IS 'Media sources (news websites)';
COMMENT ON COLUMN sources.base_url IS 'Base URL of the source (e.g., https://apa.az)';

-- ============================================================================
-- TABLE: articles
-- ============================================================================
-- News articles with full-text search

CREATE TABLE articles (
    id SERIAL PRIMARY KEY,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    url TEXT NOT NULL UNIQUE,
    title TEXT,
    raw_text TEXT,
    language TEXT DEFAULT 'az',
    published_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT now()
);

COMMENT ON TABLE articles IS 'News articles with full-text search capability';
COMMENT ON COLUMN articles.source_id IS 'Reference to the source (NOT NULL - every article must have a source)';
COMMENT ON COLUMN articles.published_at IS 'When the article was published (not when it was parsed)';

CREATE INDEX idx_articles_source ON articles(source_id);
CREATE INDEX idx_articles_published ON articles(published_at DESC);
CREATE INDEX idx_articles_language ON articles(language);

-- ============================================================================
-- TABLE: entities
-- ============================================================================
-- Canonical entities (persons, organizations, locations)

CREATE TABLE entities (
    id SERIAL PRIMARY KEY,
    entity_type entity_type_enum NOT NULL,
    canonical_name TEXT NOT NULL,
    language TEXT,
    country TEXT,
    created_at TIMESTAMP DEFAULT now(),
    UNIQUE (entity_type, canonical_name)
);

COMMENT ON TABLE entities IS 'Canonical entities (one real person/org/location = one record)';
COMMENT ON COLUMN entities.canonical_name IS 'Normalized/canonical form of the entity name';
COMMENT ON COLUMN entities.language IS 'Primary language of the canonical name';

CREATE INDEX idx_entities_type ON entities(entity_type);
CREATE INDEX idx_entities_name ON entities(canonical_name);

-- ============================================================================
-- TABLE: entity_aliases
-- ============================================================================
-- Alternative names/spellings for entities

CREATE TABLE entity_aliases (
    id SERIAL PRIMARY KEY,
    entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    alias TEXT NOT NULL,
    language TEXT,
    source TEXT,
    created_at TIMESTAMP DEFAULT now(),
    UNIQUE (entity_id, alias)
);

COMMENT ON TABLE entity_aliases IS 'Alternative names and spelling variations for entities';
COMMENT ON COLUMN entity_aliases.source IS 'Where this alias was found (article, manual, etc.)';

CREATE INDEX idx_entity_aliases_entity ON entity_aliases(entity_id);
CREATE INDEX idx_entity_aliases_alias ON entity_aliases(alias);

-- ============================================================================
-- TABLE: article_entity_mentions
-- ============================================================================
-- Entity mentions in articles (NER results)

CREATE TABLE article_entity_mentions (
    id SERIAL PRIMARY KEY,
    article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    role TEXT,
    context_snippet JSONB,
    confidence REAL DEFAULT 1.0,
    created_at TIMESTAMP DEFAULT now(),
    UNIQUE (article_id, entity_id)
);

COMMENT ON TABLE article_entity_mentions IS 'Entity mentions in articles (NER output)';
COMMENT ON COLUMN article_entity_mentions.context_snippet IS 'JSON with position and text: {"start": 92, "end": 113, "text": "..."}';
COMMENT ON COLUMN article_entity_mentions.confidence IS 'NER confidence score (0.0 to 1.0)';

CREATE INDEX idx_article_entity_article ON article_entity_mentions(article_id);
CREATE INDEX idx_article_entity_entity ON article_entity_mentions(entity_id);
CREATE INDEX idx_article_entity_context ON article_entity_mentions USING GIN(context_snippet);

-- ============================================================================
-- TABLE: events
-- ============================================================================
-- Structured events (court cases, sanctions, appointments, etc.)

CREATE TABLE events (
    id SERIAL PRIMARY KEY,
    event_type TEXT NOT NULL,
    description TEXT,
    event_date DATE,
    location TEXT,
    confidence REAL,
    created_at TIMESTAMP DEFAULT now()
);

COMMENT ON TABLE events IS 'Structured events (sanctions, court cases, etc.)';

CREATE INDEX idx_events_type ON events(event_type);
CREATE INDEX idx_events_date ON events(event_date DESC);

-- ============================================================================
-- TABLE: article_events
-- ============================================================================
-- Link between articles and events

CREATE TABLE article_events (
    article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    PRIMARY KEY (article_id, event_id)
);

COMMENT ON TABLE article_events IS 'Many-to-many: articles ↔ events';

CREATE INDEX idx_article_events_article ON article_events(article_id);
CREATE INDEX idx_article_events_event ON article_events(event_id);

-- ============================================================================
-- TABLE: event_entities
-- ============================================================================
-- Participants in events

CREATE TABLE event_entities (
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    event_role TEXT,
    PRIMARY KEY (event_id, entity_id)
);

COMMENT ON TABLE event_entities IS 'Event participants with their roles';
COMMENT ON COLUMN event_entities.event_role IS 'Role in event: accused, victim, witness, etc.';

CREATE INDEX idx_event_entities_event ON event_entities(event_id);
CREATE INDEX idx_event_entities_entity ON event_entities(entity_id);

-- ============================================================================
-- TABLE: risk_signals
-- ============================================================================
-- Compliance risk signals

CREATE TABLE risk_signals (
    id SERIAL PRIMARY KEY,
    risk_type risk_type_enum NOT NULL,
    score REAL NOT NULL CHECK (score >= 0 AND score <= 100),
    article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    event_id INTEGER REFERENCES events(id) ON DELETE SET NULL,
    entity_id INTEGER REFERENCES entities(id) ON DELETE SET NULL,
    evidence TEXT,
    created_at TIMESTAMP DEFAULT now()
);

COMMENT ON TABLE risk_signals IS 'Compliance risk signals with explainability';
COMMENT ON COLUMN risk_signals.evidence IS 'Text explanation of why this risk was identified';
COMMENT ON COLUMN risk_signals.score IS 'Risk score from 0 to 100';

CREATE INDEX idx_risk_signals_type ON risk_signals(risk_type);
CREATE INDEX idx_risk_signals_entity ON risk_signals(entity_id);
CREATE INDEX idx_risk_signals_article ON risk_signals(article_id);
CREATE INDEX idx_risk_signals_score ON risk_signals(score DESC);

-- ============================================================================
-- FULL-TEXT SEARCH
-- ============================================================================
-- Add tsvector column for full-text search

ALTER TABLE articles
ADD COLUMN search_tsv tsvector;

-- Initial population (if table has data)
UPDATE articles
SET search_tsv = to_tsvector('simple', coalesce(title, '') || ' ' || coalesce(raw_text, ''));

-- Create GIN index for fast search
CREATE INDEX idx_articles_search_tsv ON articles USING GIN (search_tsv);

-- Function to update search_tsv automatically
CREATE OR REPLACE FUNCTION articles_search_tsv_update()
RETURNS trigger AS $$
BEGIN
  NEW.search_tsv := to_tsvector(
    'simple',
    coalesce(NEW.title, '') || ' ' || coalesce(NEW.raw_text, '')
  );
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Trigger to keep search_tsv in sync
CREATE TRIGGER trg_articles_search_tsv
BEFORE INSERT OR UPDATE ON articles
FOR EACH ROW
EXECUTE FUNCTION articles_search_tsv_update();

-- ============================================================================
-- USEFUL VIEWS
-- ============================================================================

-- View: Articles with source information
CREATE OR REPLACE VIEW v_articles_with_sources AS
SELECT 
    a.id,
    a.title,
    a.url,
    a.published_at,
    a.language,
    s.name as source_name,
    s.base_url as source_url
FROM articles a
JOIN sources s ON a.source_id = s.id;

-- View: Entity mention counts
CREATE OR REPLACE VIEW v_entity_mentions AS
SELECT 
    e.id,
    e.entity_type,
    e.canonical_name,
    COUNT(aem.id) as mention_count
FROM entities e
LEFT JOIN article_entity_mentions aem ON e.id = aem.entity_id
GROUP BY e.id, e.entity_type, e.canonical_name
ORDER BY mention_count DESC;

-- ============================================================================
-- HELPER FUNCTIONS
-- ============================================================================

-- Function to get or create entity
CREATE OR REPLACE FUNCTION get_or_create_entity(
    p_entity_type entity_type_enum,
    p_canonical_name TEXT,
    p_language TEXT DEFAULT NULL
)
RETURNS INTEGER AS $$
DECLARE
    v_entity_id INTEGER;
BEGIN
    -- Try to find existing entity
    SELECT id INTO v_entity_id
    FROM entities
    WHERE entity_type = p_entity_type
      AND canonical_name = p_canonical_name;
    
    -- If not found, create it
    IF v_entity_id IS NULL THEN
        INSERT INTO entities (entity_type, canonical_name, language)
        VALUES (p_entity_type, p_canonical_name, p_language)
        RETURNING id INTO v_entity_id;
    END IF;
    
    RETURN v_entity_id;
END;
$$ LANGUAGE plpgsql;

-- ============================================================================
-- SAMPLE DATA FOR TESTING
-- ============================================================================

-- Insert sample source
INSERT INTO sources (name, base_url, language)
VALUES ('APA.az', 'https://apa.az', 'az')
ON CONFLICT (name) DO NOTHING;

-- ============================================================================
-- VERIFICATION
-- ============================================================================

-- Check tables
DO $$ 
BEGIN 
    RAISE NOTICE 'Tables created:';
    RAISE NOTICE '  - sources';
    RAISE NOTICE '  - articles';
    RAISE NOTICE '  - entities';
    RAISE NOTICE '  - entity_aliases';
    RAISE NOTICE '  - article_entity_mentions';
    RAISE NOTICE '  - events';
    RAISE NOTICE '  - article_events';
    RAISE NOTICE '  - event_entities';
    RAISE NOTICE '  - risk_signals';
    RAISE NOTICE '';
    RAISE NOTICE 'Types created:';
    RAISE NOTICE '  - entity_type_enum (PERSON, ORG, LOCATION)';
    RAISE NOTICE '  - risk_type_enum (SANCTIONS, CORRUPTION, etc.)';
    RAISE NOTICE '';
    RAISE NOTICE 'Schema ready for data import!';
END $$;
