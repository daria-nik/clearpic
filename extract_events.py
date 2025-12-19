#!/usr/bin/env python3
"""
ClearPic Event Extractor
========================
Данный скрипт извлекает события из статей, которые уже сохранены в базе данных,
используя rule-based подход на основе ключевых слов.

Скрипт обнаруживает следующие типы событий:
- Судебные разбирательства (məhkəmə, iddianame, hökm)
- Коррупция (korrupsiya, rüşvət, mənimsəmə)
- Санкции и ограничения (sanksiya, qadağa)
- Банкротство (iflas, müflis)
- Назначения на должности (təyin, vəzifə)
- Отставки и увольнения (istefa, vəzifədən azad)
- Мошенничество (fırıldaqçılıq, dələduzluq)

Requirements:
    pip install psycopg2-binary

Usage:
    python extract_events.py [--article-id ID] [--batch-size 100]

Configuration:
    DB_CONFIG словарь необходимо настроить в соответствии с настройками базы данных.
"""

import sys
import re
import argparse
from typing import Dict, List, Tuple, Optional
from datetime import datetime
import psycopg2
from psycopg2.extras import DictCursor

# ============================================================================
# DATABASE CONFIGURATION
# ============================================================================

DB_CONFIG = {
    'host': 'localhost',
    'port': 55432,
    'database': 'clearpic',
    'user': 'clearpic_user',
    'password': 'clearpic_pass'
}

# ============================================================================
# EVENT DETECTION PATTERNS
# ============================================================================

# Ключевые слова для каждого типа события
EVENT_PATTERNS = {
    'court_case': {
        'keywords': [
            # Суд
            r'\bməhkəmə\b', r'\bhakim\b', r'\biddianamə\b', 
            r'\bhökm\b', r'\bmüttəhim\b', r'\btəqsirləndirilir\b',
            r'\bcinayət işi\b', r'\bmüqavilə\b',
            r'\bapellyasiya\b',
            # Процесс
            r'\bməhkəmə prosesi\b', r'\bməhkəməyə verildi\b',
            r'\bhökmü\b', r'\bqərar\b', r'\bmüdafiə\b', r'\bproses\b',
        ],
        'description_template': 'Məhkəmə işi',
        'confidence_boost': ['məhkəmə', 'hakim', 'iddianamə']
    },
    
    'corruption': {
        'keywords': [
            # Коррупция
            r'\bkorrupsiya\b', r'\brüşvət\b', r'\bmənimsəmə\b',
            r'\bsui-istifadə\b', r'\bvəzifə səlahiyyətlərinin\b',
            r'\bqanunsuz\b',
            # Хищение
            r'\boğurluq\b', r'\btalanma\b', r'\bisrafçılıq\b',
        ],
        'description_template': 'Korrupsiya faktı',
        'confidence_boost': ['korrupsiya', 'rüşvət', 'mənimsəmə']
    },
    
    'sanctions': {
        'keywords': [
            # Санкции
            r'\bsanksiya\b', r'\bqadağa\b', r'\bməhdudiyyət\b',
            r'\bembargo\b', r'\bmüəyyən edilib\b',
            r'\bqara siyahı\b',
            # Ограничения
            r'\btədbir\b', r'\btəzyiq\b', r'\bcərimə\b',
        ],
        'description_template': 'Sanksiya tətbiqi',
        'confidence_boost': ['sanksiya', 'qadağa', 'embargo']
    },
    
    'bankruptcy': {
        'keywords': [
            # Банкротство
            r'\biflas\b', r'\bmüflis\b', r'\bləğv edildi\b',
            r'\bbağlandı\b', r'\bdayandırıldı\b',
            # Финансовые проблемы
            r'\bborc\b', r'\bödəniş qabiliyyəti\b',
            r'\bmali çətinlik\b', r'\blikvidasiya\b',
        ],
        'description_template': 'İflas hadisəsi',
        'confidence_boost': ['iflas', 'müflis', 'ləğv']
    },
    
    'appointment': {
        'keywords': [
            # Назначения
            r'\btəyin edildi\b', r'\bvəzifəyə\b', r'\btəyin olundu\b',
            # Должности
            r'\brəhbər\b', r'\bdirektor\b', r'\bsədr\b',
            r'\bnazirliyə\b', r'\bvəzifə\b', r'\bbaşçı\b', r'\brəis\b',
        ],
        'description_template': 'Vəzifəyə təyin',
        'confidence_boost': ['təyin edildi', 'vəzifəyə']
    },
    
    'dismissal': {
        'keywords': [
            # Увольнения
            r'\bistefа\b', r'\bvəzifədən azad\b', r'\bçıxarıldı\b',
            r'\bazad edildi\b',
            # Смена руководства
            r'\bdəyişdirildi\b', r'\bqovuldu\b', r'\bittiham\b',
        ],
        'description_template': 'Vəzifədən azad edilmə',
        'confidence_boost': ['istefа', 'azad edildi']
    },
    
    'fraud': {
        'keywords': [
            # Мошенничество
            r'\bfırıldaqçılıq\b', r'\bdələduzluq\b', r'\baldatma\b',
            r'\bsaxta\b',
            # Подделка
            r'\bsaxtakarlıq\b', r'\bqanunsuz əməliyyat\b',
            r'\byalan məlumat\b',
        ],
        'description_template': 'Fırıldaqçılıq faktı',
        'confidence_boost': ['fırıldaqçılıq', 'dələduzluq']
    },
    
    'crime': {
        'keywords': [
            # Преступления
            r'\bcinayət\b', r'\bqanun pozuntusu\b', r'\bqeyri-qanuni\b',
            # Расследование
            r'\baxtarış\b', r'\btutuldu\b', r'\bhəbs\b',
            r'\bzərər\b', r'\bhücum\b', r'\bzorakılıq\b',
        ],
        'description_template': 'Cinayət hadisəsi',
        'confidence_boost': ['cinayət', 'qeyri-qanuni']
    }
}

# ============================================================================
# EVENT EXTRACTION LOGIC
# ============================================================================

class EventExtractor:
    """Extracts events from article text using keyword patterns."""
    
    def __init__(self, config: Dict):
        """Initialize database connection."""
        self.config = config
        self.conn = None
        self.cursor = None
        self.stats = {
            'articles_processed': 0,
            'events_found': 0,
            'events_created': 0,
            'article_events_linked': 0,
            'entity_events_linked': 0,
            'errors': 0
        }
        # Compile regex patterns
        self.compiled_patterns = self._compile_patterns()
    
    def _compile_patterns(self) -> Dict:
        """Compile regex patterns for faster matching."""
        compiled = {}
        for event_type, config in EVENT_PATTERNS.items():
            compiled[event_type] = {
                'patterns': [re.compile(kw, re.IGNORECASE) for kw in config['keywords']],
                'description': config['description_template'],
                'boost_words': config['confidence_boost']
            }
        return compiled
    
    def connect(self):
        """Connect to PostgreSQL database."""
        try:
            self.conn = psycopg2.connect(**self.config)
            self.cursor = self.conn.cursor(cursor_factory=DictCursor)
            print(f"✓ Connected to database: {self.config['database']}")
        except Exception as e:
            print(f"✗ Database connection failed: {e}")
            sys.exit(1)
    
    def close(self):
        """Close database connection."""
        if self.cursor:
            self.cursor.close()
        if self.conn:
            self.conn.close()
        print("✓ Database connection closed")
    
    def detect_events_in_text(self, text: str, title: str = '') -> List[Dict]:
        """
        Detect events in article text using keyword patterns.
        
        Returns:
            List of detected events with type, confidence, and evidence
        """
        if not text:
            return []
        
        # Combine title and text for analysis
        full_text = f"{title} {text}".lower()
        
        detected_events = []
        
        for event_type, config in self.compiled_patterns.items():
            matches = []
            evidence_snippets = []
            
            # Check all patterns for this event type
            for pattern in config['patterns']:
                found = pattern.finditer(full_text)
                for match in found:
                    matches.append(match.group())
                    # Extract context (50 chars before and after)
                    start = max(0, match.start() - 50)
                    end = min(len(full_text), match.end() + 50)
                    snippet = full_text[start:end].strip()
                    evidence_snippets.append(f"...{snippet}...")
            
            if matches:
                # Calculate confidence based on number of matches
                base_confidence = min(len(matches) * 0.15, 0.7)
                
                # Boost confidence if high-value keywords are present
                boost = 0
                for boost_word in config['boost_words']:
                    if boost_word in full_text:
                        boost += 0.1
                
                confidence = min(base_confidence + boost, 1.0)
                
                # Create event description
                description = f"{config['description']}: {', '.join(set(matches[:3]))}"
                
                # Combine evidence snippets (max 3)
                evidence = ' | '.join(evidence_snippets[:3])
                
                detected_events.append({
                    'event_type': event_type,
                    'description': description,
                    'confidence': round(confidence, 2),
                    'evidence': evidence,
                    'match_count': len(matches)
                })
        
        # Sort by confidence
        detected_events.sort(key=lambda x: x['confidence'], reverse=True)
        
        return detected_events
    
    def insert_event(self, event_data: Dict, article_date: Optional[datetime]) -> int:
        """
        Insert event into database.
        
        Returns:
            event_id
        """
        try:
            self.cursor.execute(
                """
                INSERT INTO events (
                    event_type, description, event_date, confidence
                )
                VALUES (%s, %s, %s, %s)
                RETURNING id
                """,
                (
                    event_data['event_type'],
                    event_data['description'],
                    article_date.date() if article_date else None,
                    event_data['confidence']
                )
            )
            event_id = self.cursor.fetchone()[0]
            self.stats['events_created'] += 1
            return event_id
        
        except Exception as e:
            print(f"  ✗ Error inserting event: {e}")
            self.stats['errors'] += 1
            return None
    
    def link_article_to_event(self, article_id: int, event_id: int):
        """Link article to event."""
        try:
            self.cursor.execute(
                """
                INSERT INTO article_events (article_id, event_id)
                VALUES (%s, %s)
                ON CONFLICT DO NOTHING
                """,
                (article_id, event_id)
            )
            self.stats['article_events_linked'] += 1
        except Exception as e:
            print(f"  ✗ Error linking article to event: {e}")
    
    def link_entities_to_event(self, article_id: int, event_id: int):
        """
        Link entities mentioned in the article to the event.
        """
        try:
            # Get all entities mentioned in this article
            self.cursor.execute(
                """
                SELECT DISTINCT entity_id
                FROM article_entity_mentions
                WHERE article_id = %s
                """,
                (article_id,)
            )
            
            entity_ids = [row[0] for row in self.cursor.fetchall()]
            
            # Link each entity to the event
            for entity_id in entity_ids:
                try:
                    self.cursor.execute(
                        """
                        INSERT INTO event_entities (event_id, entity_id, event_role)
                        VALUES (%s, %s, %s)
                        ON CONFLICT DO NOTHING
                        """,
                        (event_id, entity_id, 'mentioned')
                    )
                    self.stats['entity_events_linked'] += 1
                except psycopg2.IntegrityError:
                    self.conn.rollback()
                    continue
        
        except Exception as e:
            print(f"  Error linking entities to event: {e}")
    
    def process_article(self, article: Dict):
        """Process one article to extract events."""
        article_id = article['id']
        title = article['title'] or ''
        text = article['raw_text'] or ''
        published_at = article['published_at']
        
        print(f"\nProcessing article {article_id}: {title[:50]}...")
        
        # Detect events
        detected_events = self.detect_events_in_text(text, title)
        
        if not detected_events:
            print(f"  No events detected")
            return
        
        print(f"  Found {len(detected_events)} potential event(s)")
        
        # Insert events and create links
        for event_data in detected_events:
            print(f"    • {event_data['event_type']} "
                  f"(confidence: {event_data['confidence']:.2f}, "
                  f"matches: {event_data['match_count']})")
            
            # Insert event
            event_id = self.insert_event(event_data, published_at)
            if not event_id:
                continue
            
            # Link article to event
            self.link_article_to_event(article_id, event_id)
            
            # Link entities to event
            self.link_entities_to_event(article_id, event_id)
        
        self.stats['articles_processed'] += 1
        self.stats['events_found'] += len(detected_events)
    
    def process_all_articles(self, article_id: Optional[int] = None, 
                            batch_size: int = 100):
        """
        Process all articles (or specific article) to extract events.
        
        Args:
            article_id: Process only this article (None = all articles)
            batch_size: Number of articles to process in one batch
        """
        if article_id:
            # Process single article
            self.cursor.execute(
                """
                SELECT id, title, raw_text, published_at
                FROM articles
                WHERE id = %s
                """,
                (article_id,)
            )
            articles = self.cursor.fetchall()
        else:
            # Process all articles
            self.cursor.execute(
                """
                SELECT id, title, raw_text, published_at
                FROM articles
                ORDER BY id
                """
            )
            articles = self.cursor.fetchall()
        
        total = len(articles)
        print(f"\n{'='*60}")
        print(f"Processing {total} article(s)...")
        print(f"{'='*60}")
        
        for i, article in enumerate(articles, 1):
            print(f"\n[{i}/{total}]", end=" ")
            
            try:
                self.process_article(article)
                self.conn.commit()
            
            except Exception as e:
                print(f"  ✗ Error: {e}")
                self.conn.rollback()
                self.stats['errors'] += 1
                continue
    
    def print_stats(self):
        """Print extraction statistics."""
        print("\n" + "="*60)
        print("Event Extraction Statistics:")
        print("="*60)
        print(f"Articles processed:       {self.stats['articles_processed']}")
        print(f"Events detected:          {self.stats['events_found']}")
        print(f"Events created in DB:     {self.stats['events_created']}")
        print(f"Article-Event links:      {self.stats['article_events_linked']}")
        print(f"Entity-Event links:       {self.stats['entity_events_linked']}")
        print(f"Errors:                   {self.stats['errors']}")
        print("="*60)
    
    def show_event_summary(self):
        """Show summary of detected events by type."""
        print("\n" + "="*60)
        print("Event Summary by Type:")
        print("="*60)
        
        self.cursor.execute(
            """
            SELECT 
                event_type,
                COUNT(*) as count,
                AVG(confidence) as avg_confidence
            FROM events
            GROUP BY event_type
            ORDER BY count DESC
            """
        )
        
        for row in self.cursor.fetchall():
            print(f"{row['event_type']:20s} {row['count']:4d} events "
                  f"(avg confidence: {row['avg_confidence']:.2f})")
        print("="*60)


# ============================================================================
# MAIN SCRIPT
# ============================================================================

def main():
    """Main extraction function."""
    
    # Parse command line arguments
    parser = argparse.ArgumentParser(
        description='Extract events from articles using keyword patterns'
    )
    parser.add_argument(
        '--article-id',
        type=int,
        help='Process only specific article by ID'
    )
    parser.add_argument(
        '--batch-size',
        type=int,
        default=100,
        help='Batch size for processing (default: 100)'
    )
    parser.add_argument(
        '--show-patterns',
        action='store_true',
        help='Show event patterns and exit'
    )
    
    args = parser.parse_args()
    
    # Show patterns if requested
    if args.show_patterns:
        print("\n" + "="*60)
        print("Event Detection Patterns:")
        print("="*60)
        for event_type, config in EVENT_PATTERNS.items():
            print(f"\n{event_type.upper()}:")
            print(f"  Keywords: {len(config['keywords'])} patterns")
            print(f"  Boost words: {', '.join(config['confidence_boost'])}")
        sys.exit(0)
    
    # Initialize extractor
    extractor = EventExtractor(DB_CONFIG)
    extractor.connect()
    
    try:
        # Process articles
        extractor.process_all_articles(
            article_id=args.article_id,
            batch_size=args.batch_size
        )
        
        print("\n" + "="*60)
        print("✓ Event extraction completed!")
        print("="*60)
        
        # Show statistics
        extractor.print_stats()
        extractor.show_event_summary()
    
    except KeyboardInterrupt:
        print("\n\n⚠ Extraction interrupted by user")
        extractor.conn.rollback()
    
    except Exception as e:
        print(f"\n✗ Fatal error: {e}")
        import traceback
        traceback.print_exc()
    
    finally:
        extractor.close()


if __name__ == '__main__':
    main()
