"""II давааны I шат: хугацаа хоцорч ирсэн нэмэлт (дотоод) шалгаруулалтын нэрсийг аймаг/дүүргийн мэргэжилтэнд
илгээж, эрх олгох эсэхийг лавлана.

  LATE_CSV=~/work/round2/round2_after15_picks.csv venv/bin/python manage.py shell < maintenance/round2_province_late_ask.py
  TEST=baysa.edu@gmail.com ...   # 2 аймаг/дүүргийн захидлыг тест хаяг руу
  APPLY=1 ...                    # бүх мэргэжилтэнд
Хасах: SKIP_DONE — нэмэлт оролцогчийн шийдвэрээр аль хэдийн хамрагдсан (province_extra/confirm/picks_<pid>.csv).
"""
import csv
import email
import glob
import os
from collections import defaultdict
from email.utils import parsedate_to_datetime

from django.utils import timezone

from accounts.models import Province
from emails.html import text_email
from olympiad.management.commands.first_to_second_by_school_quota import OUR_PLACES
from olympiad.models import Award, ScoreSheet
from schools.models import School
from schools.moderator import NOTICE_FROM_EMAIL, blocked_emails, norm_email, province_admins

R1 = {'C': 279, 'D': 280, 'E': 281, 'F': 282}
LBL = {'C': 'C (5-6-р анги)', 'D': 'D (7-8-р анги)', 'E': 'E (9-10-р анги)', 'F': 'F (11-12-р анги)'}
TEST = os.environ.get('TEST')
SCHOOLS = {int(x) for x in os.environ.get('SCHOOLS', '').split(',') if x.strip()}  # зөвхөн эдгээр сургууль (нэмэлт илгээлт)
APPLY = os.environ.get('APPLY') == '1'
EML = os.path.expanduser('~/work/round2/eml')
DEADLINE = os.environ.get('DEADLINE', '12 дугаар сарын 9-ний 17:00')
SIG = '\n\nХүндэтгэсэн,\n\nМатематикийн олимпиадын хороо\n'
LOG = 'logs/round2_province_extra/late_ask.log'

covered = set()
for f in glob.glob('logs/round2_province_extra/confirm/picks_*.csv'):
    covered |= {(r['level'], int(r['user_id'])) for r in csv.DictReader(open(f))}

rights = {lv: set(Award.objects.filter(olympiad_id=oid, place__in=tuple(OUR_PLACES) + ('2.1 нэмэлт эрх',)).values_list('contestant_id', flat=True))
          for lv, oid in R1.items()}


def received(src):
    uid = src.split(':')[1].strip()
    try:
        m = email.message_from_binary_file(open(f'{EML}/{uid}.eml', 'rb'))
        return timezone.localtime(parsedate_to_datetime(m['Date'])).strftime('%m-%d %H:%M')
    except Exception:
        return None


rows = defaultdict(lambda: defaultdict(list))  # pid -> school_id -> [row]
skipped = []
for r in csv.DictReader(open(os.path.expanduser(os.environ['LATE_CSV']))):
    lv, uid = r['level'], int(r['user_id'])
    if (lv, uid) in covered or uid in rights[lv]:
        skipped.append(r)
        continue
    if SCHOOLS and int(r['school_id']) not in SCHOOLS:
        continue
    s = School.objects.get(id=int(r['school_id']))
    rows[s.province_id][s.id].append(r)


def body(p, per_school):
    word = 'дүүрэг' if 'дүүрэг' in p.name else 'аймаг'
    n = sum(len(v) for v in per_school.values())
    L = ['Сайн байна уу,', '',
         'Сургуулийн квотын заагт оноо тэнцсэн сурагчдаас сонгох нэмэлт (дотоод) шалгаруулалтын нэрсийг 12 дугаар сарын '
         '2-ны 12:00 цаг хүртэл хүлээн авч, II давааны I шатны оролцогчдыг системд тусгасан. Танай ' +
         ('дүүргийн' if word == 'дүүрэг' else 'аймгийн') + f' дараах сургуулиуд нэрсээ хугацаа хоцорч ирүүлсэн тул эрх олгоогүй байна ({len(per_school)} сургууль, {n} сурагч):', '']
    for sid, rs in sorted(per_school.items(), key=lambda kv: kv[1][0]['school']):
        t = received(rs[0]['source'])
        L.append(rs[0]['school'].strip() + (f' (ирсэн: {t})' if t else ''))
        for lv in 'CDEF':
            g = [r for r in rs if r['level'] == lv]
            if g:
                L.append(f'- {LBL[lv]}: ' + ', '.join(f"{r['name']} ({r['user_id']}, {float(r['total']):g} оноо)" for r in g))
        L.append('')
    L += ['Эдгээр сурагчдад нэгдсэн байдлаар эрх олгох эсэхийг (Тийм/Үгүй) энэ имэйлд хариу болгон '
          f'{DEADLINE} цагийн дотор мэдэгдэнэ үү. Хариу ирээгүй тохиолдолд эрх олгохгүй.',
          '- Нэмэлт оролцогчийн шийдвэрээр (босго оноо эсвэл сургууль бүрд нэмэх тоо) эдгээр сурагчид хамрагдах бол '
          'тусад нь шийдэх шаардлагагүй, хариундаа энэ тухай дурдана уу.',
          '- Зөвшөөрсөн хариу ирмэгц эрхийг системд олгож, сургуульд мэдэгдэнэ.']
    return '\n'.join(L) + SIG


blocked = blocked_emails()
subject = lambda p: f'ММО-63 II даваа: {p.name} — хоцорч ирсэн нэмэлт шалгаруулалтын нэрс (эрх олгох эсэх)'
provs = sorted((Province.objects.get(id=pid) for pid in rows), key=lambda p: p.name)
print('Аймаг/дүүрэг', len(provs), 'сурагч', sum(len(v) for d in rows.values() for v in d.values()),
      '| хамрагдсан/эрхтэй тул хассан', [(r['school'], r['level'], r['user_id']) for r in skipped])
for p in provs:
    to = sorted({norm_email(u.email) for u in province_admins(p, blocked)})
    print(p.id, p.name, len(rows[p.id]), 'сургууль', sum(len(v) for v in rows[p.id].values()), 'сурагч', to)

if TEST:
    for p in [next(p for p in provs if 'аймаг' in p.name), next(p for p in provs if 'дүүрэг' in p.name)]:
        to = sorted({norm_email(u.email) for u in province_admins(p, blocked)})
        text_email(subject=f'[ТЕСТ → {", ".join(to)}] ' + subject(p), body=body(p, rows[p.id]),
                   from_email=NOTICE_FROM_EMAIL, to=[TEST], reply_to=[NOTICE_FROM_EMAIL]).send()
        print('TEST', p.name)
elif APPLY:
    with open(LOG, 'a') as log:
        for p in provs:
            to = sorted({norm_email(u.email) for u in province_admins(p, blocked)})
            if not to:
                print('SKIP', p.name); continue
            text_email(subject=subject(p), body=body(p, rows[p.id]), from_email=NOTICE_FROM_EMAIL, to=to,
                       reply_to=[NOTICE_FROM_EMAIL]).send()
            print('SENT', p.id, p.name, to, file=log, flush=True)
            print('SENT', p.id, p.name, to)
else:
    print(body(provs[0], rows[provs[0].id]))
