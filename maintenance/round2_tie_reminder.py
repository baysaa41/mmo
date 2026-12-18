"""II давааны I шат: 11-17-ны нэмэлт шалгаруулалтын мэдэгдэлд хариу ирүүлээгүй сургуулиудад сануулга.

Ашиглах (repo root-оос):
  NONRESP=.../nonresp.json python manage.py shell < maintenance/round2_tie_reminder.py          # тоо + жишээ
  NONRESP=... TEST=baysa.edu@gmail.com python manage.py shell < maintenance/round2_tie_reminder.py
  NONRESP=... APPLY=1 python manage.py shell < maintenance/round2_tie_reminder.py
NONRESP: [{"id": school_id, ...}] — хариу ирүүлээгүй сургуулиудын жагсаалт (registration@-ийн
захидал, нэгтгэсэн нэрстэй тулгаж гаргасан). Ангилал, тэнцсэн сурагчдыг DB-ээс дахин тооцно.
"""
import json
import os

from emails.html import text_email
from emails.models import EmailBounce
from schools.moderator import NOTICE_FROM_EMAIL, norm_email

src = open('maintenance/round2_tie_notice.py').read().split('\ndata = collect()')[0]
g = {'__name__': 'tie_notice'}
exec(src, g)
fmt, QUOTA_URL, SIG = g['fmt'], g['QUOTA_URL'], g['SIG']

DEADLINE = os.environ.get('DEADLINE', '12 дугаар сарын 2-ны 12:00')
TEST = os.environ.get('TEST')
APPLY = os.environ.get('APPLY') == '1'
ids = {x['id'] for x in json.load(open(os.environ['NONRESP']))}
data = {s: items for s, items in g['collect']().items() if s.id in ids}
blocked = {e.lower() for e in EmailBounce.objects.filter(bounce_type__in=['hard', 'complaint']).values_list('email', flat=True)}


def body(school, items):
    lines = [
        'Сайн байна уу,',
        '',
        f'ММО-63 II давааны I шатны нэмэлт (дотоод) шалгаруулалтаар сонгосон сурагчдын нэрсийг 11 дүгээр сарын 30-ны дотор '
        f'ирүүлэх тухай мэдэгдлийг 11 дүгээр сарын 17-нд илгээсэн. Танай сургуулиас ({school.name}) нэрс бидэнд ирээгүй байна.',
        '',
        'II давааны I шатны эцсийн оролцогчдыг 12 дугаар сарын 2-нд эцэслэнэ. Шалгаруулалт хийсэн бол сонгосон сурагчдын '
        f'нэрсийг (ангилал, ID, овог, нэр) {DEADLINE} цагийн дотор энэ имэйлд хариу болгон ирүүлнэ үү. '
        'Энэ хугацаанд ирээгүй бол нэмэлт эрх хоосон үлдэнэ.',
        '',
    ]
    for it in items:
        names = ', '.join(f'{last} {first} ({uid})' for uid, last, first in it['candidates'])
        lines += [
            f"{it['level']}: квот {it['quota']}, эрх авсан {it['picked']}. "
            f"{fmt(it['score'])} оноотой {len(it['candidates'])} сурагчаас {it['need']} сурагчийг сонгоно:",
            f'   {names}',
            '',
        ]
    lines += [
        'Анхаарах зүйл:',
        '- Зөвхөн дээр нэрлэсэн тэнцсэн сурагчдын дундаас, заасан тоонд багтаан сонгоно.',
        '- Нэрсээ аль хэдийн ирүүлсэн бол энэ имэйлд хариу болгон дахин илгээнэ үү, бид шалгаж тусгана.',
        f'- Сургуулийн квотыг {QUOTA_URL} хуудаснаас харна.',
    ]
    return '\n'.join(lines) + SIG


def send(subject, text, to):
    text_email(subject=subject, body=text, from_email=NOTICE_FROM_EMAIL, to=to, reply_to=[NOTICE_FROM_EMAIL]).send()


def recipient(school):
    for u in (school.user, school.manager):
        if u and u.email and norm_email(u.email) not in blocked:
            return u.email
    return None


subject = lambda s: f'ММО-63 II даваа: {s.name} — нэмэлт шалгаруулалтын нэрс ирээгүй ({DEADLINE} цаг хүртэл)'
print(f'Сургууль: {len(data)} / жагсаалт {len(ids)}, эрх: {sum(it["need"] for v in data.values() for it in v)}, '
      f'хүлээн авагчгүй: {[s.id for s in data if not recipient(s)]}')
if TEST:
    for s, items in sorted(data.items(), key=lambda kv: -len(kv[1]))[:2]:
        send(f'[ТЕСТ → {recipient(s)}] ' + subject(s), body(s, items), [TEST])
        print('TEST', s.id, s.name)
elif APPLY:
    sent, skipped = 0, []
    for s, items in data.items():
        to = recipient(s)
        if not to:
            skipped.append(s.id); continue
        try:
            send(subject(s), body(s, items), [to]); sent += 1
            print('SENT', s.id, to, flush=True)
        except Exception as e:
            skipped.append(s.id); print('ERR', s.id, to, e, flush=True)
    print('Илгээсэн', sent, 'алгассан', skipped)
else:
    s, items = max(data.items(), key=lambda kv: len(kv[1]))
    print(subject(s)); print(body(s, items))
