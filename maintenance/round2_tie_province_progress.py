"""II давааны I шат: нэмэлт шалгаруулалтын явцын тоймыг аймаг/дүүргийн мэргэжилтнүүдэд илгээнэ.

Ашиглах (repo root-оос):
  PICKS_CSV=... NONRESP=... [PENDING="12,669"] python manage.py shell < maintenance/round2_tie_province_progress.py
  ... TEST=baysa.edu@gmail.com ...   # хамгийн олон хариугүй сургуультай 1 аймгийн тойм тест хаяг руу
  ... APPLY=1 ...                    # бүх аймаг/дүүрэг
PICKS_CSV: нэгтгэсэн нэрс (school_id, level, user_id); NONRESP: нэрс ирүүлээгүй сургуулиуд [{"id":..}];
PENDING: тодруулга хүлээж буй сургуулиуд.
"""
import csv
import json
import os
from collections import Counter, defaultdict

from emails.html import text_email
from schools.moderator import NOTICE_FROM_EMAIL, blocked_emails, norm_email, province_admins

src = open('maintenance/round2_tie_notice.py').read().split('\ndata = collect()')[0]
g = {'__name__': 'tie_notice'}
exec(src, g)
SIG = g['SIG']

DEADLINE = os.environ.get('DEADLINE', '12 дугаар сарын 2-ны 12:00')
TEST = os.environ.get('TEST')
APPLY = os.environ.get('APPLY') == '1'
nonresp = {x['id'] for x in json.load(open(os.environ['NONRESP']))}
pending = {int(x) for x in os.environ.get('PENDING', '').split(',') if x.strip()}
picks = defaultdict(Counter)
for r in csv.DictReader(open(os.environ['PICKS_CSV'])):
    picks[int(r['school_id'])][r['level']] += 1

data = g['collect']()
by_prov = defaultdict(dict)
for s, items in data.items():
    by_prov[s.province][s] = items


def lv(it):
    return it['level'].split()[0]


def body(prov, schools):
    got, wait, none = [], [], []
    for s, items in sorted(schools.items(), key=lambda kv: kv[0].name):
        need = sum(it['need'] for it in items)
        if s.id in nonresp:
            none.append((s, items, need))
        elif s.id in pending:
            wait.append((s, items, need))
        else:
            got.append((s, items, need))
    n_got = sum(sum(picks[s.id].values()) for s, _, _ in got + wait)
    lines = [
        'Сайн байна уу,',
        '',
        f'ММО-63 II давааны I шатны нэмэлт (дотоод) шалгаруулалтын явцын мэдээллийг хүргэж байна '
        f'({prov.name}, 12 дугаар сарын 1-ний байдлаар).',
        '',
        f'- Нэмэлт шалгаруулалт хийх сургууль: {len(schools)}',
        f'- Хариу ирүүлсэн: {len(got) + len(wait)} сургууль, нийт {n_got} сурагчийн нэр хүлээн авсан',
        f'- Нэрс ирүүлээгүй: {len(none)} сургууль, {sum(n for _, _, n in none)} эрх',
        '',
        f'II давааны I шатны эцсийн оролцогчдыг 12 дугаар сарын 2-нд эцэслэнэ. Нэрс ирүүлээгүй сургуулиудад '
        f'{DEADLINE} цаг хүртэл ирүүлэхийг имэйлээр сануулсан. Энэ хугацаанд ирээгүй бол нэмэлт эрх хоосон үлдэнэ.',
    ]
    if none:
        lines += ['', 'Нэрс ирүүлээгүй сургуулиуд (ангилал: сонгох тоо):']
        lines += [f'- {s.name}: ' + ', '.join(f"{lv(it)} {it['need']}" for it in items) for s, items, _ in none]
    if wait:
        lines += ['', f'Тодруулга хүлээж буй ({DEADLINE} цаг хүртэл):']
        lines += [f'- {s.name}' for s, _, _ in wait]
    if got:
        lines += ['', 'Нэрс хүлээн авсан сургуулиуд (ангилал: хүлээн авсан нэрийн тоо):']
        for s, items, _ in got:
            c = picks[s.id]
            lines.append(f'- {s.name}: ' + (', '.join(f'{k} {c[k]}' for k in sorted(c)) if c else 'хариу ирсэн, нэмэлт нэр ороогүй'))
    lines += ['', 'Нэрс ирүүлээгүй сургуулиудад хугацаандаа ирүүлэхэд нь дэмжлэг үзүүлнэ үү. Сургуулиуд нэрсээ '
              'registration@mmo.mn хаягт 11-17-нд хүлээн авсан мэдэгдлийнхээ хариу болгон ирүүлнэ.']
    return '\n'.join(lines) + SIG


def send(subject, text, to):
    text_email(subject=subject, body=text, from_email=NOTICE_FROM_EMAIL, to=to, reply_to=[NOTICE_FROM_EMAIL]).send()


blocked = blocked_emails()
subject = lambda p: f'ММО-63 II даваа: {p.name} — нэмэлт шалгаруулалтын явц (12-01)'
print('Аймаг/дүүрэг:', len(by_prov), 'хүлээн авагчгүй:',
      [p.name for p in by_prov if not province_admins(p, blocked)])
if TEST:
    p = max(by_prov, key=lambda p: sum(s.id in nonresp for s in by_prov[p]))
    to = sorted({norm_email(u.email) for u in province_admins(p, blocked)})
    send(f'[ТЕСТ → {", ".join(to)}] ' + subject(p), body(p, by_prov[p]), [TEST])
    print('TEST', p.name)
elif APPLY:
    n = 0
    for p, schools in by_prov.items():
        to = sorted({norm_email(u.email) for u in province_admins(p, blocked)})
        if not to:
            print('SKIP', p.name); continue
        send(subject(p), body(p, schools), to); n += 1
        print('SENT', p.id, p.name, to, flush=True)
    print('Илгээсэн', n, '/', len(by_prov))
else:
    p = max(by_prov, key=lambda p: sum(s.id in nonresp for s in by_prov[p]))
    print(subject(p)); print(body(p, by_prov[p]))
