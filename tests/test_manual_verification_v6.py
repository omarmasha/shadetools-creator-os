from __future__ import annotations

import json
from pathlib import Path

from creator_repository import CreatorRepository


def make_db(path: Path):
    import sqlite3
    conn = sqlite3.connect(path)
    conn.executescript('''
    CREATE TABLE creators (
      creator_key TEXT PRIMARY KEY, creator_name TEXT, country_code TEXT, tier TEXT,
      primary_platform TEXT, primary_followers INTEGER, business_email TEXT,
      record_status TEXT, availability_confirmed TEXT DEFAULT 'Unknown',
      collaboration_status TEXT DEFAULT 'Not contacted', outreach_status TEXT DEFAULT 'Not contacted',
      assigned_to TEXT DEFAULT '', last_contact_date TEXT DEFAULT '', next_action TEXT DEFAULT '',
      notes TEXT DEFAULT '', data_json TEXT NOT NULL, checked_at TEXT
    );
    ''')
    data = {
      'creator_key':'abc','creator_name':'Creator','country_code':'','base_country':'',
      'country_confidence':'Not verified','country_sources':0,'tier':'Low',
      'primary_platform':'YouTube','primary_followers':200000,'business_email':'',
      'record_status':'Needs Review','contact_ready':False,'primary_contact':'',
      'identity_confidence':90,'content_status':'Pass','activity_status':'Active',
      'review_notes':'Country missing',
    }
    conn.execute('''INSERT INTO creators(creator_key,creator_name,country_code,tier,primary_platform,
      primary_followers,business_email,record_status,data_json,checked_at)
      VALUES(?,?,?,?,?,?,?,?,?,?)''',('abc','Creator','','Low','YouTube',200000,'','Needs Review',json.dumps(data),'2026-07-11'))
    conn.commit(); conn.close()


def test_repository_manual_override_updates_json_and_indexed_columns(tmp_path: Path):
    db = tmp_path/'creators.db'; make_db(db)
    repo = CreatorRepository(db)
    assert repo.update_creator('abc', {
      'country_code':'AE','base_country':'United Arab Emirates',
      'country_confidence':'Manually verified by ShadeTools operator',
      'country_basis':'Official bio','country_sources':2,
      'primary_contact_type':'WhatsApp','primary_contact':'+971501234567',
      'contact_ready':True,'contact_verification':'Manual',
      'record_status':'Outreach Ready',
    })
    item=repo.get_creator('abc')
    assert item['country_code']=='AE'
    assert item['base_country']=='United Arab Emirates'
    assert item['primary_contact']=='+971501234567'
    assert item['contact_ready'] is True
    assert item['record_status']=='Outreach Ready'
