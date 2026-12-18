"""ММО-63 I давааны дүн ба шударга оролцооны тайланг сургууль, аймаг/дүүрэг, нийслэлд илгээнэ.

Тайлангуудыг урьдчилан гаргасан байх ёстой:
  python manage.py fairplay_report --all-schools     # reports/fairplay/schools/
  python manage.py fairplay_report --all-provinces   # reports/fairplay/provinces/
  python manage.py fairplay_report --zone 5          # reports/fairplay/..._z5.pdf

Ашиглах (repo root-оос):
  python manage.py shell < maintenance/fairplay_send.py                         # тоо, хүлээн авагчид (илгээхгүй)
  TEST=baysa.edu@gmail.com python manage.py shell < maintenance/fairplay_send.py # жишээ 3 имэйл тест хаяг руу
  APPLY=1 python manage.py shell < maintenance/fairplay_send.py                 # жинхэнэ илгээлт
Орчны хувьсагч:
  FROM_EMAIL=...                — илгээгч ба reply-to хаяг (заавал)
  WHAT=schools,provinces,city   — алийг нь илгээх (default: бүгд)
  ONLY="12,823"                 — зөвхөн эдгээр сургууль/аймгийн ID
Лог: logs/fairplay_send.csv — аль хэдийн илгээсэн хүлээн авагчийг дахин илгээхгүй (давтан ажиллуулж болно).
"""
import csv
import datetime
import os
import time

from django.conf import settings
from openpyxl import load_workbook

from accounts.models import Province, Zone
from emails.html import text_email
from emails.models import EmailBounce
from schools.models import School
from schools.moderator import email_problem, norm_email, province_admins

OUT = os.path.join(settings.BASE_DIR, 'reports', 'fairplay')
TAG = 'fairplay_ММО63_round1'
LOG = os.path.join(settings.BASE_DIR, 'logs', 'fairplay_send.csv')
UB_ZONE = 5
# Илгээгч (мөн reply-to). Орчны хувьсагчаар заавал өгнө: FROM_EMAIL=... (жишээ нь хорооны хариуцагчийн хаяг)
FROM_EMAIL = os.environ.get('FROM_EMAIL', '')
TEST = os.environ.get('TEST')
APPLY = os.environ.get('APPLY') == '1'
WHAT = set((os.environ.get('WHAT') or 'schools,provinces,city').split(','))
ONLY = {int(x) for x in os.environ.get('ONLY', '').split(',') if x.strip()}
SIG = '\n\nХүндэтгэсэн,\n\nМатематикийн олимпиадын хороо\n'
NOTE = (
    'Шударга оролцооны хэсэг нь ЗӨВХӨН МЭДЭЭЛЭЛ бөгөөд хэн нэгэн хуулсан гэдгийн нотолгоо биш, '
    'сурагч, багш, сургуульд шийтгэл ногдуулах үндэслэл болохгүй. Зорилго нь ирэх жилүүдэд олимпиадыг '
    'илүү шударга зохион байгуулахад анхаарах зүйлийг удирдлагад мэдээлэх явдал юм.\n\n'
    'Тайланд сурагчдын нэр, дүн орсон тул НИЙТЭД ТҮГЭЭХГҮЙ байхыг хүсье.'
)

# Албан мэдэгдэл: unsubscribe-ийг үл тоомсорлоно, зөвхөн hard bounce/complaint-ийг хасна.
BLOCKED = {e.lower() for e in EmailBounce.objects.filter(bounce_type__in=['hard', 'complaint'])
           .values_list('email', flat=True)}


def ok(user):
    return user is not None and email_problem(user, BLOCKED) is None


def files(sub, suffix):
    base = os.path.join(OUT, sub, f'{TAG}{suffix}') if sub else os.path.join(OUT, f'{TAG}{suffix}')
    pdf, xlsx = base + '.pdf', base + '.xlsx'
    return (pdf, xlsx) if os.path.exists(pdf) and os.path.exists(xlsx) else None


def max_risk(xlsx):
    """«Сургууль» хуудасны эрсдлийн баганаас хамгийн өндрийг буцаана."""
    order = {'Шинжлээгүй': -1, 'Хэвийн': 0, 'Бага': 1, 'Дунд': 2, 'Өндөр': 3}
    ws = load_workbook(xlsx, read_only=True)['Сургууль']
    vals = [order.get(r[13], -1) for r in ws.iter_rows(min_row=2, values_only=True) if r and len(r) > 13]
    return max(vals, default=-1)


def school_body(school, risk):
    if risk >= 2:
        finding = ('Танай сургуульд зарим сурагчийн хариулт хоорондоо хэвийн хэмжээнээс илүү ижил байх дохио илэрсэн тул '
                   'тайлангийн 3-р хэсэгт буй зохион байгуулалтын зөвлөмжид онцгой анхаарал хандуулахыг хүсье.')
    elif risk == 1:
        finding = ('Танай сургуульд сурагчдын хариулт хоорондоо ижил байх сул дохио илэрсэн. '
                   'Тайлангийн 3-р хэсэгт буй зохион байгуулалтын зөвлөмжийг ирэх жилээс анхаарна уу.')
    else:
        finding = ('Танай сургуульд сурагчдын хариулт хэт ижил байх дохио илрээгүй. '
                   'Олимпиадыг шударга зохион байгуулсанд баярлалаа.')
    return '\n'.join([
        'Сайн байна уу,',
        '',
        f'ММО-63 олимпиадын I даваанд танай сургуулиас ({school.name}) оролцсон сурагчдын '
        'дүн ба шударга оролцооны тайланг хавсаргав. Тайлан хоёр хэсэгтэй:',
        '',
        '1. Дүнгийн харьцуулалт — сургуулийн дүнг аймаг/дүүрэг болон улсын дүнтэй харьцуулсан, '
        'бодлого бүрийн гүйцэтгэл, сурагч бүрийн оноо ба байр.',
        '2. Шударга оролцоо — сурагчдын хариулт хоорондоо хэвийн хэмжээнээс илүү ижил байгаа эсэхийг '
        'статистик аргаар шалгасан үр дүн.',
        '',
        finding,
        '',
        NOTE,
        '',
        'Хавсралт: PDF тайлан, Excel (дэлгэрэнгүй тоо баримт). Асуулт байвал энэ имэйлд хариу бичнэ үү.',
    ]) + SIG


def province_body(prov):
    return '\n'.join([
        'Сайн байна уу,',
        '',
        f'ММО-63 олимпиадын I давааны {prov.name}-ийн дүн ба шударга оролцооны тайланг хавсаргав. '
        'Тайланд аймаг/дүүргийн дүнг улсынхтай харьцуулсан байдал, сургууль бүрийн дүн, '
        'шударга оролцооны үзүүлэлт (сургууль бүрээр) багтсан.',
        '',
        'Сургууль бүрийн дэлгэрэнгүй тайланг тухайн сургуулийн удирдлагад тус тусад нь илгээлээ.',
        '',
        NOTE,
        '',
        'Хавсралт: PDF тайлан, Excel (дэлгэрэнгүй тоо баримт). Асуулт байвал энэ имэйлд хариу бичнэ үү.',
    ]) + SIG


def city_body():
    return '\n'.join([
        'Сайн байна уу,',
        '',
        'ММО-63 олимпиадын I давааны Улаанбаатар хотын (бүх дүүргийн нэгдсэн) дүн ба шударга '
        'оролцооны тайланг хавсаргав. Тайланд нийслэлийн дүнг улсынхтай харьцуулсан байдал, '
        'дүүрэг болон сургууль бүрийн дүн, шударга оролцооны үзүүлэлт багтсан.',
        '',
        'Дүүрэг бүрийн тайланг дүүргийн мэргэжилтнүүдэд, сургууль бүрийнхийг сургуулийн удирдлагад '
        'тус тусад нь илгээлээ.',
        '',
        NOTE,
        '',
        'Хавсралт: PDF тайлан, Excel (дэлгэрэнгүй тоо баримт). Асуулт байвал энэ имэйлд хариу бичнэ үү.',
    ]) + SIG


def safe(name):
    return ''.join(c for c in name if c not in '/\\:*?"<>|').strip()


def build(subject, body, to, fs, label):
    msg = text_email(subject=subject, body=body, from_email=FROM_EMAIL, to=to,
                     reply_to=[FROM_EMAIL])
    pdf, xlsx = fs
    with open(pdf, 'rb') as f:
        msg.attach(f'ММО-63 I даваа - {safe(label)}.pdf', f.read(), 'application/pdf')
    with open(xlsx, 'rb') as f:
        msg.attach(f'ММО-63 I даваа - {safe(label)}.xlsx', f.read(),
                   'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    return msg


# ---------------------------------------------------------------------------
jobs = []  # (kind, id, label, to[], subject, body, files)
missing, no_email = [], []

if 'schools' in WHAT:
    sdir = os.path.join(OUT, 'schools')
    sids = sorted(int(f[len(TAG) + 2:-4]) for f in os.listdir(sdir) if f.endswith('.pdf')) if os.path.isdir(sdir) else []
    for school in School.objects.filter(id__in=sids).select_related('manager', 'user', 'province').order_by('id'):
        if ONLY and school.id not in ONLY:
            continue
        fs = files('schools', f'_s{school.id}')
        if not fs:
            missing.append(('school', school.id))
            continue
        # Удирдлага (менежер); имэйл нь хаалттай/байхгүй бол бүртгэгч багш руу
        to = school.manager.email if ok(school.manager) else school.user.email if ok(school.user) else None
        if not to:
            no_email.append(('school', school.id, school.name, school.province.name if school.province else ''))
            continue
        risk = max_risk(fs[1])
        jobs.append(('school', school.id, school.name, [norm_email(to)],
                     f'ММО-63 I даваа: {school.name} — дүн ба шударга оролцооны тайлан',
                     school_body(school, risk), fs))

if 'provinces' in WHAT:
    for prov in Province.objects.order_by('id'):
        if ONLY and prov.id not in ONLY:
            continue
        fs = files('provinces', f'_p{prov.id}')
        if not fs:
            continue
        to = sorted({norm_email(u.email) for u in province_admins(prov, BLOCKED)})
        if not to:
            no_email.append(('province', prov.id, prov.name, ''))
            continue
        jobs.append(('province', prov.id, prov.name, to,
                     f'ММО-63 I даваа: {prov.name} — дүн ба шударга оролцооны тайлан',
                     province_body(prov), fs))

if 'city' in WHAT and not ONLY:
    zone = Zone.objects.get(id=UB_ZONE)
    fs = files('', f'_z{UB_ZONE}')
    cp = zone.contact_person
    if fs and ok(cp):
        jobs.append(('city', UB_ZONE, 'Улаанбаатар хот', [norm_email(cp.email)],
                     'ММО-63 I даваа: Улаанбаатар хот — дүн ба шударга оролцооны тайлан', city_body(), fs))
    else:
        no_email.append(('city', UB_ZONE, 'Улаанбаатар', 'файл эсвэл имэйл байхгүй'))

sent_before = set()
if os.path.exists(LOG):
    with open(LOG, encoding='utf-8') as f:
        for r in csv.DictReader(f):
            if r['status'] == 'SENT':
                sent_before.add((r['kind'], r['id'], r['to']))

pending = [j for j in jobs if (j[0], str(j[1]), ','.join(j[3])) not in sent_before]
print(f"Илгээх: сургууль {sum(j[0] == 'school' for j in pending)}, аймаг/дүүрэг "
      f"{sum(j[0] == 'province' for j in pending)}, хот {sum(j[0] == 'city' for j in pending)} "
      f"(өмнө илгээсэн {len(jobs) - len(pending)})")
print(f'Тайлангийн файлгүй: {len(missing)}; имэйлгүй: {len(no_email)}')
for x in no_email:
    print('  имэйлгүй:', *x)

if (TEST or APPLY) and '@' not in FROM_EMAIL:
    raise SystemExit('FROM_EMAIL орчны хувьсагчийг өгнө үү')
print('Илгээгч:', FROM_EMAIL or '(FROM_EMAIL өгөөгүй)')

if TEST:
    sample = []
    for kind in ('school', 'province', 'city'):
        cands = [j for j in jobs if j[0] == kind]
        want = {int(x) for x in os.environ.get(f'TEST_{kind.upper()}', '').split(',') if x.strip()}
        if want:
            cands = [j for j in cands if j[1] in want]
        sample += cands if want else cands[:1]
    for kind, id_, label, to, subject, body, fs in sample:
        build(f'[ТЕСТ → {", ".join(to)}] {subject}', body, [TEST], fs, label).send()
        print('TEST', kind, id_, label, '→', TEST, '(жинхэнэ:', ', '.join(to), ')')
elif APPLY:
    new = not os.path.exists(LOG)
    with open(LOG, 'a', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        if new:
            w.writerow(['time', 'kind', 'id', 'label', 'to', 'status', 'error'])
        for kind, id_, label, to, subject, body, fs in pending:
            try:
                build(subject, body, to, fs, label).send()
                status, err = 'SENT', ''
            except Exception as e:  # noqa: BLE001 — лог руу бичээд үргэлжлүүлнэ
                status, err = 'ERR', str(e)[:300]
            w.writerow([datetime.datetime.now().isoformat(timespec='seconds'), kind, id_, label,
                        ','.join(to), status, err])
            f.flush()
            print(status, kind, id_, ','.join(to), err, flush=True)
            time.sleep(0.15)  # SES 14/сек хязгаараас доогуур
else:
    j = next((j for j in jobs if j[0] == 'school'), None)
    if j:
        print('\n--- Жишээ (сургууль) ---\nTo:', j[3], '\nSubject:', j[4], '\n\n' + j[5])
