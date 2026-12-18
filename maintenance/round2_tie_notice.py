"""II давааны I шат: квотдоо хүрээгүй (зааг дээр оноо тэнцсэн) сургуулиудад нэмэлт
шалгаруулалтын мэдэгдэл, аймаг/дүүргийн мэргэжилтнүүдэд тойм илгээнэ.

Ашиглах (repo root-оос):
  python manage.py shell < maintenance/round2_tie_notice.py                       # зөвхөн тоо, урьдчилсан харагдац
  TEST=baysa.edu@gmail.com python manage.py shell < maintenance/round2_tie_notice.py   # жишээ имэйлүүд тест хаяг руу
  APPLY=1 python manage.py shell < maintenance/round2_tie_notice.py               # жинхэнэ илгээлт
Орчны хувьсагч:
  EXCLUDE="12,227,..."  — нэрсээ аль хэдийн ирүүлсэн сургуулиуд
  DEADLINE="11 дүгээр сарын 30"
"""
import os
from collections import defaultdict

from django.contrib.auth.models import User

from emails.html import text_email
from olympiad.models import Award, Olympiad, ScoreSheet
from olympiad.utils.round2_quota import compute_school_quota_table
from olympiad.management.commands.first_to_second_by_school_quota import OUR_PLACES
from schools.models import School
from schools.moderator import NOTICE_FROM_EMAIL, blocked_emails, norm_email, province_admins

R1 = {279: 'C (5-6-р анги)', 280: 'D (7-8-р анги)', 281: 'E (9-10-р анги)', 282: 'F (11-12-р анги)'}
EXCLUDE = {int(x) for x in os.environ.get('EXCLUDE', '').split(',') if x.strip()}
DEADLINE = os.environ.get('DEADLINE', '11 дүгээр сарын 30')
TEST = os.environ.get('TEST')
ONLY = {int(x) for x in os.environ.get('ONLY', '').split(',') if x.strip()}  # зөвхөн эдгээр сургууль (аймгийн тойм илгээхгүй)
FORCE_UNSUB = os.environ.get('FORCE_UNSUB') == '1'  # албан мэдэгдэл: unsubscribe-ийг үл тоомсорлоно (hard bounce биш)
APPLY = os.environ.get('APPLY') == '1'
QUOTA_URL = 'https://www.mmo.mn/olympiads/round2-quota/'
SIG = '\n\nХүндэтгэсэн,\n\nМатематикийн олимпиадын хороо\n'


def fmt(x):
    return ('%g' % x)


def collect():
    """{school: [ {level, quota, picked, need, score, candidates[(id,last,first)]} ]}"""
    result = defaultdict(list)
    for oid, level in R1.items():
        round2 = Olympiad.objects.get(id=oid).next_round
        rights = set(Award.objects.filter(olympiad_id=oid, place__in=OUR_PLACES).values_list('contestant_id', flat=True))
        sheets = defaultdict(list)
        for s in (ScoreSheet.objects.filter(olympiad_id=oid, is_official=True, total__gt=0)
                  .select_related('user').order_by('-total', 'user__last_name', 'user__first_name')):
            sheets[s.school_id].append(s)
        tables = {}
        for school in School.objects.filter(id__in=list(sheets)).select_related('province', 'user'):
            if school.id in EXCLUDE:
                continue
            if school.province_id not in tables:
                t = compute_school_quota_table(school.province, round2)
                tables[school.province_id] = {d['school'].id: d['total_quota'] for d in t['schools_data'] if d['school']}
            quota = tables[school.province_id].get(school.id) or 0
            rows = sheets[school.id]
            picked = [s for s in rows if s.user_id in rights]
            rest = [s for s in rows if s.user_id not in rights]
            need = quota - len(picked)
            if need <= 0 or not rest:
                continue
            top = rest[0].total
            cands = [s for s in rest if s.total == top]
            result[school].append({
                'level': level, 'quota': quota, 'picked': len(picked), 'need': min(need, len(cands)),
                'score': top, 'candidates': [(s.user_id, s.user.last_name, s.user.first_name) for s in cands],
            })
    return result


def school_body(school, items):
    lines = [
        'Сайн байна уу,',
        '',
        f'ММО-63 II давааны I шат (аймаг, дүүргийн олимпиад)-ын сургуулийн квотын сүүлийн байранд оноо тэнцсэн тул '
        f'систем танай сургуулийн ({school.name}) дараах ангилалд квотыг бүрэн олгоогүй байна. Журмын дагуу сургууль тэнцсэн '
        f'сурагчдын дунд нэмэлт (дотоод) шалгаруулалт явуулж, квотдоо багтаан сонгоно.',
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
        f'Шалгарсан сурагчдын нэрсийг (ангилал, ID, овог, нэр) {DEADLINE}-ны дотор энэ имэйлд хариу болгон ирүүлнэ үү.',
        '',
        'Анхаарах зүйл:',
        '- Шалгаруулалтын сэдэв, зохион байгуулалтыг сургууль хариуцна.',
        '- Зөвхөн дээр нэрлэсэн тэнцсэн сурагчдын дундаас сонгоно. 0 оноотой эсвэл I даваанд оролцоогүй сурагч квотод орохгүй.',
        '- Эрх авсан сурагч оролцохгүй бол оронд нь өөр сурагч оруулахгүй.',
        f'- Сургуулийн квотыг {QUOTA_URL} хуудаснаас харна.',
    ]
    return '\n'.join(lines) + SIG


def province_body(province, data):
    total_need = sum(it['need'] for items in data.values() for it in items)
    lines = [
        'Сайн байна уу,',
        '',
        f'ММО-63 II давааны I шатанд {province.name}-ийн {len(data)} сургуулийн квотын сүүлийн байранд оноо тэнцсэн тул '
        f'систем нийт {total_need} эрхийг олгоогүй байна. Эдгээр сургууль тэнцсэн сурагчдын дунд нэмэлт шалгаруулалт '
        f'явуулж, нэрсээ {DEADLINE}-ны дотор registration@mmo.mn хаягт ирүүлэх тухай мэдэгдлийг сургууль бүрийн '
        'бүртгэгч багшид илгээлээ. Тойм:',
        '',
    ]
    for school, items in sorted(data.items(), key=lambda kv: kv[0].name):
        parts = '; '.join(
            f"{it['level'].split()[0]}: квот {it['quota']}, эрхтэй {it['picked']}, "
            f"{fmt(it['score'])} оноотой {len(it['candidates'])}-аас {it['need']}"
            for it in items)
        lines.append(f'- {school.name}: {parts}')
    lines += [
        '',
        'Сургуулиудад шалгаруулалтаа хугацаандаа зохион байгуулж, нэрсээ ирүүлэхэд нь дэмжлэг үзүүлнэ үү. '
        'Аль хэдийн нэрсээ ирүүлсэн сургуулиуд энэ жагсаалтад ороогүй.',
    ]
    return '\n'.join(lines) + SIG


def send(subject, body, to):
    text_email(subject=subject, body=body, from_email=NOTICE_FROM_EMAIL, to=to,
               reply_to=[NOTICE_FROM_EMAIL]).send()


data = collect()
by_province = defaultdict(dict)
for school, items in data.items():
    by_province[school.province][school] = items

blocked = blocked_emails()
if FORCE_UNSUB:
    from emails.models import EmailBounce
    blocked = {e.lower() for e in EmailBounce.objects.filter(bounce_type__in=['hard', 'complaint']).values_list('email', flat=True)}
if ONLY:
    data = {s: v for s, v in data.items() if s.id in ONLY}
no_email = [s for s in data if not (s.user and s.user.email) or norm_email(s.user.email) in blocked]
print(f'Сургууль: {len(data)}, ангилал-мөр: {sum(len(v) for v in data.values())}, '
      f'эрх: {sum(it["need"] for v in data.values() for it in v)}, аймаг/дүүрэг: {len(by_province)}, '
      f'имэйлгүй/хаалттай бүртгэгч: {len(no_email)}')

if TEST:
    sample = sorted(data.items(), key=lambda kv: -len(kv[1]))[:2]
    for school, items in sample:
        send(f'[ТЕСТ → {school.user.email if school.user else "—"}] ММО-63 II даваа: {school.name} — нэмэлт шалгаруулалт',
             school_body(school, items), [TEST])
    prov = max(by_province, key=lambda p: len(by_province[p]))
    send(f'[ТЕСТ → {", ".join(norm_email(u.email) for u in province_admins(prov, blocked))}] '
         f'ММО-63 II даваа: {prov.name} — нэмэлт шалгаруулалтын тойм',
         province_body(prov, by_province[prov]), [TEST])
    print('Тест илгээсэн:', [s.name for s, _ in sample], prov.name)
elif APPLY:
    sent, skipped, prov_sent = 0, [], 0
    for school, items in data.items():
        to = school.user.email if school not in no_email else None
        if not to and school.manager and school.manager.email and norm_email(school.manager.email) not in blocked:
            to = school.manager.email  # бүртгэгчийн имэйл хаалттай → менежер рүү
        if not to:
            skipped.append(school)
            continue
        try:
            send(f'ММО-63 II даваа: {school.name} — нэмэлт шалгаруулалт ({DEADLINE}-ны дотор)',
                 school_body(school, items), [to])
            sent += 1
            print('SENT', school.id, to, flush=True)
        except Exception as e:
            skipped.append(school)
            print('ERR', school.id, to, e, flush=True)
    for prov, schools in ([] if ONLY else by_province.items()):
        to = sorted({norm_email(u.email) for u in province_admins(prov, blocked)})
        if to:
            send(f'ММО-63 II даваа: {prov.name} — нэмэлт шалгаруулалтын тойм', province_body(prov, schools), to)
            prov_sent += 1
            print('PROV', prov.id, to, flush=True)
    print('Сургууль:', sent, 'Алгассан:', [(s.id, s.name) for s in skipped], 'Аймаг/дүүрэг:', prov_sent, '/', len(by_province))
else:
    school, items = max(data.items(), key=lambda kv: len(kv[1]))
    print(school_body(school, items))
    for s in no_email[:20]:
        print('  имэйлгүй:', s.id, s.name, s.user.email if s.user else None)
