from pathlib import Path
from datetime import datetime, timedelta, timezone
import unittest
from reminder import parse, traffic_start


class ReminderTests(unittest.TestCase):
    def setUp(self):
        self.html = Path('tests/fixtures/stadium.html').read_text(encoding='utf-8')

    def test_real_page(self):
        games = parse(self.html)
        self.assertEqual(len(games), 6)
        self.assertEqual(games[0]['start'], '2026-11-07T17:30:00+02:00')

    def test_current_stadium_card_layout_and_existing_uids(self):
        html = Path('tests/fixtures/stadium-cards.html').read_text(encoding='utf-8')
        games = parse(html)
        expected = [
            ('b32bccc3d32ad4731640ec16bc269e04', '2026-12-21T20:30:00+02:00'),
            ('36de12e96c4346dbc8ee344e4917873d', '2026-12-26T17:30:00+02:00'),
            ('8c3db25009c0f962e1bd83848c57bb8e', '2026-12-30T19:45:00+02:00'),
            ('e791aa3be60fb789331d1ba6c6154268', '2027-01-02T15:00:00+02:00'),
        ]
        self.assertEqual([(g['uid'], g['start']) for g in games],
                         [(uid + '@sammy-offer-reminder', start) for uid, start in expected])
        self.assertEqual(traffic_start(games[0]).isoformat(), '2026-12-21T17:30:00+02:00')
        moved = parse(html.replace('21/12/2026', '22/12/2026'))
        self.assertEqual([g['uid'] for g in games], [g['uid'] for g in moved])
        self.assertNotEqual(games[0]['start'], moved[0]['start'])

    def test_current_layout_rejects_partial_and_empty_scrapes(self):
        html = Path('tests/fixtures/stadium-cards.html').read_text(encoding='utf-8')
        with self.assertRaises(ValueError):
            parse(html.replace('17:30', 'TBD'))
        with self.assertRaises(ValueError):
            parse(html.replace('somt-away', 'changed-away-class'))
        with self.assertRaises(ValueError):
            parse('<div class="somt-grid"></div>')

    def test_reschedule_preserves_identity(self):
        before = parse(self.html)[0]
        after = parse(self.html.replace('07/11/2026', '08/11/2026'))[0]
        self.assertEqual(before['uid'], after['uid'])
        self.assertNotEqual(before['start'], after['start'])

    def test_invalid_source_fails(self):
        with self.assertRaises(ValueError):
            parse('<html>Unavailable</html>')
        with self.assertRaises(ValueError):
            parse(self.html.replace('17:30', 'TBD'))

    def test_twenty_hundred_game_traffic_starts_at_1700(self):
        game = dict(parse(self.html)[0], start='2026-11-07T20:00:00+02:00')
        self.assertEqual(traffic_start(game).strftime('%H:%M'), '17:00')
        summer = dict(game, start='2027-08-07T20:00:00+03:00')
        self.assertEqual(traffic_start(summer).isoformat(), '2027-08-07T17:00:00+03:00')
        self.assertEqual(traffic_start(game, daily_start='16:05').strftime('%H:%M'), '16:05')
        with self.assertRaises(ValueError):
            traffic_start(game, daily_start='21:00')


    def test_traffic_duration_across_daylight_saving_transition(self):
        game = dict(parse(self.html)[0], start='2026-10-25T04:00:00+02:00')
        start = traffic_start(game)
        kickoff = datetime.fromisoformat(game['start'])
        self.assertEqual(kickoff - start.astimezone(timezone.utc), timedelta(hours=3))

if __name__ == '__main__':
    unittest.main()
