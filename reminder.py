"""Scrape Sammy Ofer fixtures and export a calendar without email access."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
from html.parser import HTMLParser
from pathlib import Path
import re
from urllib.parse import quote
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

SOURCE = 'https://www.haifa-stadium.co.il/' + quote('לוח_המשחקים_באצטדיון') + '/'
LOCAL = ZoneInfo('Asia/Jerusalem')


class Paragraphs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.items = []
        self.current = None

    def handle_starttag(self, tag, attrs):
        if tag == 'p':
            self.current = ''
        elif tag == 'br' and self.current is not None:
            self.current += ' '

    def handle_data(self, data):
        if self.current is not None:
            self.current += data

    def handle_endtag(self, tag):
        if tag == 'p' and self.current is not None:
            self.items.append(' '.join(self.current.split()))
            self.current = None


class FixtureCards(HTMLParser):
    """Read the new stadium's upcoming grid, not its featured or archive grids."""
    def __init__(self):
        super().__init__()
        self.div_depth = 0
        self.grid_depth = None
        self.found_grid = False
        self.cards = []
        self.card = None
        self.field = None
        self.field_tag = None
        self.parts = []

    def handle_starttag(self, tag, attrs):
        classes = set((dict(attrs).get('class') or '').split())
        if tag == 'div':
            self.div_depth += 1
            if ('somt-grid' in classes
                    and not classes.intersection({'is-single', 'is-archive'})):
                if self.found_grid:
                    raise ValueError('Multiple upcoming grids')
                self.found_grid = True
                self.grid_depth = self.div_depth
        if self.grid_depth is None:
            return
        if tag == 'article':
            if self.card is not None or 'somt-card' not in classes:
                raise ValueError('Unexpected fixture card layout')
            self.card = {'meta': []}
        if self.card is None:
            return
        fields = {'somt-home': 'home', 'somt-away': 'away',
                  'somt-subtitle': 'competition', 'somt-meta-item': 'meta'}
        for cls, key in fields.items():
            if cls in classes:
                if self.field is not None:
                    raise ValueError('Unexpected nested fixture field')
                self.field, self.field_tag, self.parts = key, tag, []

    def handle_data(self, data):
        if self.field is not None:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if self.field is not None and tag == self.field_tag:
            value = ' '.join(''.join(self.parts).split())
            if self.field == 'meta':
                self.card['meta'].append(value)
            elif self.field in self.card:
                raise ValueError('Duplicate fixture field')
            else:
                self.card[self.field] = value
            self.field = self.field_tag = None
        if tag == 'article' and self.card is not None:
            self.cards.append(self.card)
            self.card = None
        if tag == 'div':
            if self.div_depth == self.grid_depth:
                if self.card is not None:
                    raise ValueError('Incomplete fixture card')
                self.grid_depth = None
            self.div_depth -= 1

    def rows(self):
        if self.card is not None or self.grid_depth is not None:
            raise ValueError('Incomplete upcoming fixture grid')
        for card in self.cards:
            if (not all(card.get(k) for k in ('competition', 'home', 'away'))
                    or len(card['meta']) != 2
                    or not re.fullmatch(r'\d{2}/\d{2}/\d{4}', card['meta'][0])
                    or not re.fullmatch(r'\d{1,2}:\d{2}', card['meta'][1])):
                raise ValueError('Fixture layout changed or kickoff unconfirmed; refusing a partial scrape')
            yield card['competition'], card['home'], ' '.join(card['meta']), card['away']


def legacy_rows(html):
    # Keep supporting the old Elementor layout and its captured regression tests.
    for section in re.findall(r'<section\b[^>]*elementor-inner-section[^>]*>(.*?)</section>', html, re.S):
        parser = Paragraphs()
        parser.feed(section)
        rows = parser.items
        if not any(re.search(r'\d{2}/\d{2}/\d{4}', row) for row in rows):
            continue
        if len(rows) != 4:
            raise ValueError('Fixture layout changed; refusing a partial scrape')
        yield rows


def parse(html):
    cards = FixtureCards()
    cards.feed(html)
    cards.close()
    rows = cards.rows() if cards.found_grid else legacy_rows(html)
    games = []
    for competition, home, when, away in rows:
        date = re.search(r'\d{2}/\d{2}/\d{4}', when).group()
        time = re.search(r'\b\d{1,2}:\d{2}\b', when)
        if not time:
            raise ValueError(f'Kickoff time unconfirmed: {home} / {away}')
        start = datetime.strptime(date + ' ' + time.group(), '%d/%m/%Y %H:%M').replace(tzinfo=LOCAL)
        # Season + competition/round + teams survives kickoff changes.
        season = start.year if start.month >= 7 else start.year - 1
        identity = f'{season}|{competition}|{home}|{away}'
        uid = hashlib.sha256(identity.encode()).hexdigest()[:32] + '@sammy-offer-reminder'
        game = dict(uid=uid, title=f'{home} – {away}', competition=competition, start=start.isoformat())
        if any(g['uid'] == uid for g in games):
            raise ValueError('Duplicate fixture identity')
        games.append(game)
    if not games:
        raise ValueError('No fixtures found; source may be empty or its layout changed')
    return games


def traffic_start(game, lead_minutes=180, daily_start=None):
    kickoff = datetime.fromisoformat(game['start']).astimezone(LOCAL)
    if daily_start:
        hour, minute = map(int, daily_start.split(':'))
        start = kickoff.replace(hour=hour, minute=minute)
    else:
        start = (kickoff.astimezone(timezone.utc) - timedelta(minutes=lead_minutes)).astimezone(LOCAL)
    if start >= kickoff:
        raise ValueError('Traffic block must start before kickoff')
    return start


def main():
    cli = argparse.ArgumentParser(description='Export the Sammy Ofer traffic calendar. No email access required.')
    cli.add_argument('--html', type=Path, help='Read a saved stadium page')
    cli.add_argument('--output', type=Path, default=Path('output/sammy-ofer-traffic.ics'))
    cli.add_argument('--data', type=Path, default=Path('data/calendar'))
    cli.add_argument('--lead-minutes', type=int, choices=(120, 180, 235, 240), default=180)
    args = cli.parse_args()
    if args.html:
        html = args.html.read_text(encoding='utf-8')
    else:
        with urlopen(Request(SOURCE, headers={'User-Agent': 'SammyOferReminder/1.0'}), timeout=30) as response:
            html = response.read().decode('utf-8')
    from subscriptions import Store
    from calendar_feed import build_feed
    store = Store(args.data)
    store.sync(parse(html))
    data, _ = build_feed(store, args.lead_minutes)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(data)
    print(f'Calendar exported to {args.output}')


if __name__ == '__main__':
    main()
