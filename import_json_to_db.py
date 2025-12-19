#!/usr/bin/env python3
"""
ClearPic JSON to PostgreSQL Importer
====================================
This script imports news articles with extracted entities from JSON into PostgreSQL.

Requirements:
    pip install psycopg2-binary python-dateutil

Usage:
    python import_json_to_db.py output_1.json

Configuration:
    Edit DB_CONFIG dictionary below with your database credentials.
"""

import json
import sys
import re
from datetime import datetime
from typing import Dict, List, Optional, Tuple
import psycopg2
from psycopg2.extras import Json
from dateutil import parser as date_parser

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
# NORMALIZATION FUNCTIONS
# ============================================================================

def normalize_organization_name(name: str) -> str:
    """
    Normalize organization name to canonical form.
    
    Examples:
        "APA-Economics (Dövlət Statistika...)" -> "APA-Economics"
        "ƏMDX-dən APA-Economics" -> "APA-Economics"
        "Mərkəzi" -> "Mərkəzi Bank" (needs manual mapping)
    """
    # Remove text in parentheses
    name = re.sub(r'\s*\([^)]*\)', '', name)
    
    # Remove common prefixes
    name = re.sub(r'^.*?-dən\s+', '', name)  # "ƏMDX-dən APA" -> "APA"
    
    # Strip whitespace
    name = name.strip()
    
    # Manual mappings for known cases
    MANUAL_MAPPINGS = {
        'Mərkəzi': 'Mərkəzi Bank',
        'Bankın': 'Bank',  
        'APA-Economics': 'APA-Economics',
        'IEA': 'Beynəlxalq Energetika Agentliyi',
    }
    
    if name in MANUAL_MAPPINGS:
        return MANUAL_MAPPINGS[name]
    
    return name


def normalize_person_name(name: str) -> str:
    """
    Normalize person name to canonical form.
    
    Examples:
        "İ. Əliyev" -> "İlham Əliyev" (needs manual mapping)
        "Ильхам Алиев" -> "İlham Əliyev" (transliteration)
    """
    # For now, just clean up
    name = name.strip()
    
    # TODO: Add transliteration logic if needed
    # TODO: Add known person mappings
    
    return name


def parse_azerbaijani_date(date_str: str) -> Optional[datetime]:
    """
    Parse Azerbaijani date string to datetime.
    
    Input: "12 dekabr 2025 15:36 (UTC +04:00)"
    Output: datetime(2025, 12, 12, 15, 36)
    """
    if not date_str:
        return None
    
    try:
        # Remove UTC timezone info
        date_str = date_str.split('(UTC')[0].strip()
        
        # Azerbaijani month names to English
        MONTHS = {
            'yanvar': 'January', 'fevral': 'February',
            'mart': 'March', 'aprel': 'April',
            'may': 'May', 'iyun': 'June',
            'iyul': 'July', 'avqust': 'August',
            'sentyabr': 'September', 'oktyabr': 'October',
            'noyabr': 'November', 'dekabr': 'December'
        }
        
        for az_month, en_month in MONTHS.items():
            date_str = date_str.replace(az_month, en_month)
        
        # Parse the date
        return date_parser.parse(date_str)
    
    except Exception as e:
        print(f"Warning: Could not parse date '{date_str}': {e}")
        return None


def extract_base_url(url: str) -> str:
    """
    Extract base URL from full URL.
    
    Examples:
        "https://apa.az/economy" -> "https://apa.az"
        "https://trend.az/news/politics" -> "https://trend.az"
    """
    match = re.match(r'(https?://[^/]+)', url)
    if match:
        return match.group(1)
    return url


def get_source_name(base_url: str) -> str:
    """
    Get friendly source name from base URL.
    
    Examples:
        "https://apa.az" -> "APA.az"
        "https://trend.az" -> "Trend.az"
    """
    match = re.search(r'//([^/]+)', base_url)
    if match:
        domain = match.group(1)
        # Capitalize first letter
        return domain[0].upper() + domain[1:] if domain else domain
    return base_url


# ============================================================================
# DATABASE OPERATIONS
# ============================================================================

class DatabaseImporter:
    """Handles all database operations for importing JSON data."""
    
    def __init__(self, config: Dict):
        """Initialize database connection."""
        self.config = config
        self.conn = None
        self.cursor = None
        self.stats = {
            'sources': 0,
            'articles': 0,
            'entities': 0,
            'aliases': 0,
            'mentions': 0,
            'errors': 0
        }
    
    def connect(self):
        """Connect to PostgreSQL database."""
        try:
            self.conn = psycopg2.connect(**self.config)
            self.cursor = self.conn.cursor()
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
    
    def get_or_create_source(self, source_url: str, language: str = 'az') -> int:
        """
        Get existing source ID or create new source.
        
        Returns:
            source_id (int)
        """
        base_url = extract_base_url(source_url)
        source_name = get_source_name(base_url)
        
        # Try to find existing source
        self.cursor.execute(
            "SELECT id FROM sources WHERE base_url = %s",
            (base_url,)
        )
        result = self.cursor.fetchone()
        
        if result:
            return result[0]
        
        # Create new source
        self.cursor.execute(
            """
            INSERT INTO sources (name, base_url, language)
            VALUES (%s, %s, %s)
            RETURNING id
            """,
            (source_name, base_url, language)
        )
        source_id = self.cursor.fetchone()[0]
        self.stats['sources'] += 1
        return source_id
    
    def insert_article(self, article_data: Dict, source_id: int) -> Optional[int]:
        """
        Insert article into database.
        
        Returns:
            article_id (int) or None if already exists
        """
        # Check if article already exists
        self.cursor.execute(
            "SELECT id FROM articles WHERE url = %s",
            (article_data['url'],)
        )
        if self.cursor.fetchone():
            print(f"  ⊘ Article already exists: {article_data['url']}")
            return None
        
        # Parse published date
        published_at = parse_azerbaijani_date(article_data.get('article_date'))
        
        # Insert article
        try:
            self.cursor.execute(
                """
                INSERT INTO articles (
                    source_id, url, title, raw_text, language, published_at
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    source_id,
                    article_data['url'],
                    article_data.get('title'),
                    article_data.get('text'),
                    'az',  # Assume Azerbaijani
                    published_at
                )
            )
            article_id = self.cursor.fetchone()[0]
            self.stats['articles'] += 1
            return article_id
        
        except Exception as e:
            print(f"  ✗ Error inserting article: {e}")
            self.stats['errors'] += 1
            return None
    
    def get_or_create_entity(
        self, 
        entity_type: str, 
        name: str, 
        language: str = 'az'
    ) -> int:
        """
        Get existing entity ID or create new entity.
        
        Args:
            entity_type: 'PERSON', 'ORG', or 'LOCATION'
            name: canonical name
            language: primary language of the name
        
        Returns:
            entity_id (int)
        """
        # Normalize name based on type
        if entity_type == 'ORG':
            canonical_name = normalize_organization_name(name)
        elif entity_type == 'PERSON':
            canonical_name = normalize_person_name(name)
        else:  # LOCATION
            canonical_name = name.strip()
        
        # Try to find existing entity
        self.cursor.execute(
            """
            SELECT id FROM entities 
            WHERE entity_type = %s AND canonical_name = %s
            """,
            (entity_type, canonical_name)
        )
        result = self.cursor.fetchone()
        
        if result:
            return result[0]
        
        # Create new entity
        self.cursor.execute(
            """
            INSERT INTO entities (entity_type, canonical_name, language)
            VALUES (%s, %s, %s)
            RETURNING id
            """,
            (entity_type, canonical_name, language)
        )
        entity_id = self.cursor.fetchone()[0]
        self.stats['entities'] += 1
        return entity_id
    
    def add_entity_alias(
        self, 
        entity_id: int, 
        alias: str, 
        language: str = 'az'
    ):
        """
        Add an alias for an entity (if different from canonical name).
        """
        # Check if alias already exists
        self.cursor.execute(
            """
            SELECT 1 FROM entity_aliases 
            WHERE entity_id = %s AND alias = %s
            """,
            (entity_id, alias)
        )
        if self.cursor.fetchone():
            return  # Alias already exists
        
        # Insert alias
        try:
            self.cursor.execute(
                """
                INSERT INTO entity_aliases (entity_id, alias, language, source)
                VALUES (%s, %s, %s, 'json_import')
                """,
                (entity_id, alias, language)
            )
            self.stats['aliases'] += 1
        except psycopg2.IntegrityError:
            # Duplicate alias, ignore
            self.conn.rollback()
    
    def insert_entity_mention(
        self,
        article_id: int,
        entity_id: int,
        mention_data: Dict,
        article_text: str
    ):
        """
        Insert entity mention in article.
        
        Args:
            mention_data: dict with 'start_char' and 'end_char'
            article_text: full text of article (to extract context)
        """
        # Extract context snippet
        try:
            start = int(mention_data['start_char'])
            end = int(mention_data['end_char'])
            snippet_text = article_text[start:end] if article_text else ''
            
            context_json = {
                'start': start,
                'end': end,
                'text': snippet_text
            }
        except (ValueError, KeyError, IndexError):
            context_json = None
        
        # Check if mention already exists
        self.cursor.execute(
            """
            SELECT 1 FROM article_entity_mentions 
            WHERE article_id = %s AND entity_id = %s
            """,
            (article_id, entity_id)
        )
        if self.cursor.fetchone():
            return  # Mention already exists
        
        # Insert mention
        try:
            self.cursor.execute(
                """
                INSERT INTO article_entity_mentions (
                    article_id, entity_id, context_snippet, confidence
                )
                VALUES (%s, %s, %s, %s)
                """,
                (article_id, entity_id, Json(context_json), 1.0)
            )
            self.stats['mentions'] += 1
        except psycopg2.IntegrityError:
            # Duplicate mention, ignore
            self.conn.rollback()
    
    def process_article(self, article_data: Dict):
        """
        Process one article: insert article, entities, and mentions.
        """
        print(f"\nProcessing: {article_data.get('title', 'Untitled')[:60]}...")
        
        # Get or create source
        source_id = self.get_or_create_source(article_data['source'])
        
        # Insert article
        article_id = self.insert_article(article_data, source_id)
        if not article_id:
            return  # Article already exists or error
        
        print(f"  Article inserted (ID: {article_id})")
        
        # Get article text for context extraction
        article_text = article_data.get('text', '')
        
        # Process extracted entities
        extracted = article_data.get('extracted_entities', {})
        
        # Process organizations
        for org in extracted.get('organisations', []):
            entity_id = self.get_or_create_entity('ORG', org['name'])
            
            # Add alias if different from canonical name
            self.add_entity_alias(entity_id, org['name'])
            
            # Insert mention
            self.insert_entity_mention(
                article_id, 
                entity_id, 
                org.get('mentions', {}),
                article_text
            )
        
        # Process persons
        for person in extracted.get('persons', []):
            entity_id = self.get_or_create_entity('PERSON', person['name'])
            self.add_entity_alias(entity_id, person['name'])
            self.insert_entity_mention(
                article_id,
                entity_id,
                person.get('mentions', {}),
                article_text
            )
        
        # Process locations
        for location in extracted.get('locations', []):
            entity_id = self.get_or_create_entity('LOCATION', location['name'])
            self.add_entity_alias(entity_id, location['name'])
            self.insert_entity_mention(
                article_id,
                entity_id,
                location.get('mentions', {}),
                article_text
            )
        
        print(f"  ✓ Entities and mentions processed")
    
    def commit(self):
        """Commit transaction."""
        self.conn.commit()
    
    def rollback(self):
        """Rollback transaction."""
        self.conn.rollback()
    
    def print_stats(self):
        """Print import statistics."""
        print("\n" + "=" * 60)
        print("Import Statistics:")
        print("=" * 60)
        print(f"Sources created:      {self.stats['sources']}")
        print(f"Articles inserted:    {self.stats['articles']}")
        print(f"Entities created:     {self.stats['entities']}")
        print(f"Aliases added:        {self.stats['aliases']}")
        print(f"Mentions inserted:    {self.stats['mentions']}")
        print(f"Errors:               {self.stats['errors']}")
        print("=" * 60)


# ============================================================================
# MAIN SCRIPT
# ============================================================================

def main():
    """Main import function."""
    
    # Check command line arguments
    if len(sys.argv) < 2:
        print("Usage: python import_json_to_db.py <json_file>")
        print("\nExample:")
        print("  python import_json_to_db.py output_1.json")
        sys.exit(1)
    
    json_file = sys.argv[1]
    
    # Load JSON data
    print(f"Loading JSON file: {json_file}")
    try:
        with open(json_file, 'r', encoding='utf-8') as f:
            data = json.load(f)
        print(f"✓ Loaded {len(data)} articles")
    except Exception as e:
        print(f"✗ Error loading JSON: {e}")
        sys.exit(1)
    
    # Initialize database importer
    importer = DatabaseImporter(DB_CONFIG)
    importer.connect()
    
    # Process all articles
    print("\n" + "=" * 60)
    print("Starting import...")
    print("=" * 60)
    
    try:
        for i, article in enumerate(data, 1):
            print(f"\n[{i}/{len(data)}]", end=" ")
            
            try:
                importer.process_article(article)
                importer.commit()  # Commit after each article
            
            except Exception as e:
                print(f"  ✗ Error processing article: {e}")
                importer.rollback()
                importer.stats['errors'] += 1
                continue
        
        print("\n" + "=" * 60)
        print("✓ Import completed successfully!")
        print("=" * 60)
    
    except KeyboardInterrupt:
        print("\n\n⚠ Import interrupted by user")
        importer.rollback()
    
    finally:
        # Print statistics
        importer.print_stats()
        importer.close()


if __name__ == '__main__':
    main()
