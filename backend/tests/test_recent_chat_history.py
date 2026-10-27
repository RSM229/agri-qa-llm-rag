import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.db_models import Message
from app.services.storage_service import StorageService
from app.routers.chat import _history_for_current_turn


class RecentChatHistoryTests(unittest.TestCase):
    def test_limit_returns_recent_messages_in_chronological_order(self):
        engine = create_engine('sqlite:///:memory:')
        Message.__table__.create(engine)
        with Session(engine) as db:
            for i in range(12):
                db.add(Message(id=str(i), session_id='test', role='user', content=f'turn-{i}',
                               created_at=datetime(2026, 1, 1) + timedelta(seconds=i)))
            db.commit()
            rows = StorageService(db).get_messages('test', limit=3)
            self.assertEqual([r.content for r in rows], ['turn-9', 'turn-10', 'turn-11'])
            self.assertEqual(len(StorageService(db).get_messages('test')), 12)
        engine.dispose()

    def test_current_turn_is_last_even_when_timestamp_order_ties(self):
        old = SimpleNamespace(id='old', role='assistant', content='prior answer')
        current = SimpleNamespace(id='current', role='user', content='current question')
        with patch('app.routers.chat.settings.CHAT_HISTORY_LIMIT', 2):
            history = _history_for_current_turn([current, old], current)
        self.assertEqual(history[-1], {'role': 'user', 'content': 'current question'})
        self.assertEqual(sum(m['content'] == 'current question' for m in history), 1)


if __name__ == '__main__':
    unittest.main()
