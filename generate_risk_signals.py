#!/usr/bin/env python3
"""
ClearPic Risk Signal Generator
===============================
Данный скрипт формирует сигналы compliance-рисков на основе:
- выявленных событий (результат работы extract_events.py);
- типов и упоминаний сущностей;
- анализа содержимого статей.

Формируемые типы рисков:
- SANCTIONS — риски, связанные с санкциями и ограничениями
- CORRUPTION — коррупционные правонарушения
- FRAUD — мошенничество и обман
- COURT_CASE — судебные разбирательства
- BANKRUPTCY — банкротство и финансовая несостоятельность
- CRIME_LINK — связи с криминальной деятельностью

Requirements:
    pip install psycopg2-binary

Usage:
    python generate_risk_signals.py [--min-confidence 0.5]

Configuration:
    Edit DB_CONFIG dictionary below with your database credentials.
"""

import sys
import re
import argparse
from typing import Dict, List, Optional, Tuple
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
# RISK GENERATION RULES
# ============================================================================

# Mapping: event_type → risk_type + base_score
EVENT_TO_RISK_MAPPING = {
    'court_case': {
        'risk_type': 'COURT_CASE',
        'base_score': 60,
        'description': 'Məhkəmə prosesi ilə əlaqədar risk'
    },
    'corruption': {
        'risk_type': 'CORRUPTION',
        'base_score': 85,
        'description': 'Korrupsiya faktı ilə əlaqədar yüksək risk'
    },
    'sanctions': {
        'risk_type': 'SANCTIONS',
        'base_score': 90,
        'description': 'Sanksiya tətbiqi ilə əlaqədar kritik risk'
    },
    'bankruptcy': {
        'risk_type': 'BANKRUPTCY',
        'base_score': 75,
        'description': 'İflas riski'
    },
    'fraud': {
        'risk_type': 'FRAUD',
        'base_score': 80,
        'description': 'Fırıldaqçılıq faktı ilə əlaqədar risk'
    },
    'crime': {
        'risk_type': 'CRIME_LINK',
        'base_score': 70,
        'description': 'Cinayət hadisəsi ilə əlaqədar risk'
    },
    'appointment': None,  # No risk
    'dismissal': {
        'risk_type': 'COURT_CASE',  # Dismissals might indicate problems
        'base_score': 40,
        'description': 'Vəzifədən azad edilmə ilə əlaqədar potensial risk'
    }
}

# Ключевые слова для усиления риска (boost risk score)
RISK_BOOST_KEYWORDS = {
    'CORRUPTION': [
        r'\brüşvət\b', r'\bmənimsəmə\b', r'\bsui-istifadə\b',
        r'\bqanunsuz\b', r'\boğurluq\b'
    ],
    'SANCTIONS': [
        r'\bsanksiya\b', r'\bqadağa\b', r'\bqara siyahı\b',
        r'\bembargo\b'
    ],
    'FRAUD': [
        r'\bfırıldaqçılıq\b', r'\bsaxta\b', r'\baldatma\b',
        r'\bsaxtakarlıq\b'
    ],
    'COURT_CASE': [
        r'\bməhkəmə\b', r'\biddianamə\b', r'\bhökm\b',
        r'\bproses\b'
    ],
    'BANKRUPTCY': [
        r'\biflas\b', r'\bborc\b', r'\bmali çətinlik\b',
        r'\blikvidasiya\b'
    ],
    'CRIME_LINK': [
        r'\bcinayət\b', r'\bqeyri-qanuni\b', r'\bhəbs\b'
    ]
}

# Negative keywords that reduce risk score
RISK_REDUCTION_KEYWORDS = [
    r'\byox\b', r'\binkar\b',
    r'\bbəraət\b', r'\brədd edildi\b',
    r'\bbağlandı\b', r'\bdayandırıldı\b', r'\bəsassız\b'
]

# ============================================================================
# RISK SIGNAL GENERATOR
# ============================================================================

class RiskSignalGenerator:
    """Generates compliance risk signals from events and entities."""
    
    def __init__(self, config: Dict, min_confidence: float = 0.5):
        """Initialize database connection."""
        self.config = config
        self.min_confidence = min_confidence
        self.conn = None
        self.cursor = None
        self.stats = {
            'events_processed': 0,
            'risks_created': 0,
            'risks_skipped': 0,
            'errors': 0
        }
        # Compile regex patterns
        self.boost_patterns = self._compile_boost_patterns()
        self.reduction_patterns = [re.compile(kw, re.IGNORECASE) 
                                   for kw in RISK_REDUCTION_KEYWORDS]
    
    def _compile_boost_patterns(self) -> Dict:
        """Compile boost keyword patterns."""
        compiled = {}
        for risk_type, keywords in RISK_BOOST_KEYWORDS.items():
            compiled[risk_type] = [re.compile(kw, re.IGNORECASE) 
                                   for kw in keywords]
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
    
    def calculate_risk_score(
        self, 
        event: Dict, 
        article_text: str,
        base_score: int
    ) -> Tuple[int, str]:
        """
        Calculate final risk score based on event confidence and article content.
        
        Returns:
            (final_score, explanation)
        """
        # Start with base score from event type
        score = base_score
        explanations = [f"Базовый балл: {base_score}"]
        
        # Adjust by event confidence
        confidence_factor = event['confidence']
        score = int(score * confidence_factor)
        explanations.append(f"Коэффициент уверенности: {confidence_factor:.2f}")
        
        # Get risk type from event mapping
        event_config = EVENT_TO_RISK_MAPPING.get(event['event_type'])
        if not event_config:
            return 0, "No risk mapping for this event type"
        
        risk_type = event_config['risk_type']
        article_lower = article_text.lower()
        
        # Check for boost keywords in article
        boost_count = 0
        if risk_type in self.boost_patterns:
            for pattern in self.boost_patterns[risk_type]:
                matches = pattern.findall(article_lower)
                boost_count += len(matches)
        
        if boost_count > 0:
            boost = min(boost_count * 5, 20)  # +5 per keyword, max +20
            score += boost
            explanations.append(f"Усиление по ключевым словам: +{boost} ({boost_count} совпадений)")
        
        # Check for reduction keywords
        reduction_count = 0
        for pattern in self.reduction_patterns:
            matches = pattern.findall(article_lower)
            reduction_count += len(matches)
        
        if reduction_count > 0:
            reduction = min(reduction_count * 10, 30)  # -10 per keyword, max -30
            score -= reduction
            explanations.append(f"Снижение (отрицание/оправдание): -{reduction}")
        
        # Cap score between 0 and 100
        score = max(0, min(100, score))
        
        return score, " | ".join(explanations)
    
    def generate_evidence(self, event: Dict, article: Dict) -> str:
        """
        Generate evidence text for risk signal.
        """
        evidence_parts = []
        
        # Event description
        evidence_parts.append(f"Событие: {event['description']}")
        
        # Event confidence
        evidence_parts.append(f"Уверенность события: {event['confidence']:.2f}")
        
        # Article title
        if article['title']:
            evidence_parts.append(f"Заголовок: {article['title'][:100]}")
        
        # Source
        evidence_parts.append(f"Источник: {article['url']}")
        
        # Date
        if article['published_at']:
            date_str = article['published_at'].strftime('%Y-%m-%d')
            evidence_parts.append(f"Дата публикации: {date_str}")
        
        return " | ".join(evidence_parts)
    
    def get_event_entities(self, event_id: int) -> List[int]:
        """Get all entity IDs associated with an event."""
        self.cursor.execute(
            """
            SELECT entity_id
            FROM event_entities
            WHERE event_id = %s
            """,
            (event_id,)
        )
        return [row['entity_id'] for row in self.cursor.fetchall()]
    
    def create_risk_signal(
        self,
        risk_type: str,
        score: int,
        article_id: int,
        event_id: int,
        entity_id: Optional[int],
        evidence: str
    ) -> bool:
        """
        Create risk signal in database.
        
        Returns:
            True if created, False if already exists
        """
        # Check if risk signal already exists
        self.cursor.execute(
            """
            SELECT 1 FROM risk_signals
            WHERE article_id = %s 
              AND event_id = %s 
              AND entity_id IS NOT DISTINCT FROM %s
              AND risk_type = %s
            """,
            (article_id, event_id, entity_id, risk_type)
        )
        
        if self.cursor.fetchone():
            return False  # Already exists
        
        # Insert risk signal
        try:
            self.cursor.execute(
                """
                INSERT INTO risk_signals (
                    risk_type, score, article_id, event_id, 
                    entity_id, evidence
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (risk_type, score, article_id, event_id, 
                 entity_id, evidence)
            )
            self.stats['risks_created'] += 1
            return True
        
        except Exception as e:
            print(f"  ✗ Error creating risk signal: {e}")
            self.stats['errors'] += 1
            return False
    
    def process_event(self, event: Dict):
        """
        Process one event to generate risk signals.
        """
        event_id = event['id']
        event_type = event['event_type']
        
        # Check if this event type generates risks
        event_config = EVENT_TO_RISK_MAPPING.get(event_type)
        if not event_config:
            self.stats['risks_skipped'] += 1
            return
        
        # Check event confidence
        if event['confidence'] < self.min_confidence:
            print(f"  ⊘ Event {event_id} skipped (low confidence: {event['confidence']:.2f})")
            self.stats['risks_skipped'] += 1
            return
        
        print(f"\n🔍 Processing event {event_id}: {event_type} "
              f"(confidence: {event['confidence']:.2f})")
        
        # Get associated article
        self.cursor.execute(
            """
            SELECT a.id, a.title, a.raw_text, a.published_at, a.url
            FROM articles a
            JOIN article_events ae ON a.id = ae.article_id
            WHERE ae.event_id = %s
            """,
            (event_id,)
        )
        
        article = self.cursor.fetchone()
        if not article:
            print(f"  ✗ No article found for event {event_id}")
            self.stats['errors'] += 1
            return
        
        # Calculate risk score
        base_score = event_config['base_score']
        risk_type = event_config['risk_type']
        article_text = article['raw_text'] or ''
        
        final_score, score_explanation = self.calculate_risk_score(
            event, article_text, base_score
        )
        
        # Generate evidence
        evidence = self.generate_evidence(event, article)
        evidence += f" | Расчёт риска: {score_explanation}"
        
        print(f"  Risk type: {risk_type}")
        print(f"  Final score: {final_score}")
        
        # Get entities associated with this event
        entity_ids = self.get_event_entities(event_id)
        
        if entity_ids:
            # Create risk signal for each entity
            for entity_id in entity_ids:
                created = self.create_risk_signal(
                    risk_type=risk_type,
                    score=final_score,
                    article_id=article['id'],
                    event_id=event_id,
                    entity_id=entity_id,
                    evidence=evidence
                )
                if created:
                    # Get entity name for logging
                    self.cursor.execute(
                        "SELECT canonical_name FROM entities WHERE id = %s",
                        (entity_id,)
                    )
                    entity_name = self.cursor.fetchone()['canonical_name']
                    print(f"    ✓ Risk signal created for entity: {entity_name}")
        else:
            # Create risk signal without entity (article-level risk)
            created = self.create_risk_signal(
                risk_type=risk_type,
                score=final_score,
                article_id=article['id'],
                event_id=event_id,
                entity_id=None,
                evidence=evidence
            )
            if created:
                print(f"    ✓ Risk signal created (article-level)")
        
        self.stats['events_processed'] += 1
    
    def process_all_events(self):
        """Process all events to generate risk signals."""
        # Get all events
        self.cursor.execute(
            """
            SELECT 
                id, event_type, description, confidence
            FROM events
            ORDER BY confidence DESC, id
            """
        )
        
        events = self.cursor.fetchall()
        total = len(events)
        
        print(f"\n{'='*60}")
        print(f"Processing {total} event(s)...")
        print(f"Minimum confidence threshold: {self.min_confidence}")
        print(f"{'='*60}")
        
        for i, event in enumerate(events, 1):
            print(f"\n[{i}/{total}]", end=" ")
            
            try:
                self.process_event(event)
                self.conn.commit()
            
            except Exception as e:
                print(f"  ✗ Error: {e}")
                self.conn.rollback()
                self.stats['errors'] += 1
                continue
    
    def print_stats(self):
        """Print generation statistics."""
        print("\n" + "="*60)
        print("Risk Signal Generation Statistics:")
        print("="*60)
        print(f"Events processed:         {self.stats['events_processed']}")
        print(f"Risk signals created:     {self.stats['risks_created']}")
        print(f"Events skipped:           {self.stats['risks_skipped']}")
        print(f"Errors:                   {self.stats['errors']}")
        print("="*60)
    
    def show_risk_summary(self):
        """Show summary of generated risks."""
        print("\n" + "="*60)
        print("Risk Summary by Type:")
        print("="*60)
        
        self.cursor.execute(
            """
            SELECT 
                risk_type,
                COUNT(*) as count,
                AVG(score) as avg_score,
                MAX(score) as max_score
            FROM risk_signals
            GROUP BY risk_type
            ORDER BY avg_score DESC
            """
        )
        
        for row in self.cursor.fetchall():
            print(f"{row['risk_type']:15s} "
                  f"{row['count']:4d} signals | "
                  f"avg: {row['avg_score']:5.1f} | "
                  f"max: {row['max_score']:3.0f}")
        
        print("="*60)
    
    def show_high_risk_entities(self, limit: int = 10):
        """Show entities with highest risk scores."""
        print("\n" + "="*60)
        print(f"Top {limit} High-Risk Entities:")
        print("="*60)
        
        self.cursor.execute(
            """
            SELECT 
                e.canonical_name,
                e.entity_type,
                COUNT(rs.id) as risk_count,
                AVG(rs.score) as avg_risk,
                MAX(rs.score) as max_risk
            FROM entities e
            JOIN risk_signals rs ON e.id = rs.entity_id
            GROUP BY e.id, e.canonical_name, e.entity_type
            ORDER BY avg_risk DESC, risk_count DESC
            LIMIT %s
            """,
            (limit,)
        )
        
        for i, row in enumerate(self.cursor.fetchall(), 1):
            print(f"{i:2d}. {row['canonical_name']:30s} "
                  f"({row['entity_type']:8s}) | "
                  f"{row['risk_count']:2d} risks | "
                  f"avg: {row['avg_risk']:5.1f} | "
                  f"max: {row['max_risk']:3.0f}")
        
        print("="*60)


# ============================================================================
# MAIN SCRIPT
# ============================================================================

def main():
    """Main generation function."""
    
    # Parse command line arguments
    parser = argparse.ArgumentParser(
        description='Generate compliance risk signals from events'
    )
    parser.add_argument(
        '--min-confidence',
        type=float,
        default=0.5,
        help='Minimum event confidence to generate risk (default: 0.5)'
    )
    parser.add_argument(
        '--show-mappings',
        action='store_true',
        help='Show event-to-risk mappings and exit'
    )
    
    args = parser.parse_args()
    
    # Show mappings if requested
    if args.show_mappings:
        print("\n" + "="*60)
        print("Event Type → Risk Type Mappings:")
        print("="*60)
        for event_type, config in EVENT_TO_RISK_MAPPING.items():
            if config:
                print(f"{event_type:15s} → {config['risk_type']:15s} "
                      f"(base score: {config['base_score']})")
            else:
                print(f"{event_type:15s} → No risk generated")
        print("="*60)
        sys.exit(0)
    
    # Initialize generator
    generator = RiskSignalGenerator(
        DB_CONFIG, 
        min_confidence=args.min_confidence
    )
    generator.connect()
    
    try:
        # Process all events
        generator.process_all_events()
        
        print("\n" + "="*60)
        print("✓ Risk signal generation completed!")
        print("="*60)
        
        # Show statistics
        generator.print_stats()
        generator.show_risk_summary()
        generator.show_high_risk_entities()
    
    except KeyboardInterrupt:
        print("\n\n⚠ Generation interrupted by user")
        generator.conn.rollback()
    
    except Exception as e:
        print(f"\n✗ Fatal error: {e}")
        import traceback
        traceback.print_exc()
    
    finally:
        generator.close()


if __name__ == '__main__':
    main()
