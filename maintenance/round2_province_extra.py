"""II давааны I шат: аймаг/дүүргийн мэргэжилтнүүдэд эцсийн оролцогчдын дүнг илгээж,
удирдамжийн 5.7/6.4-ийн дагуу ангилал бүрээр нэмэлт оролцогч оруулах эсэхийг Excel-ээр лавлана.

Ашиглах (repo root-оос):
  python manage.py shell < maintenance/round2_province_extra.py                     # тоо + жишээ текст, Excel-үүдийг OUT-д
  TEST=baysa.edu@gmail.com python manage.py shell < maintenance/round2_province_extra.py   # 1 аймаг, 1 дүүрэг тест
  APPLY=1 python manage.py shell < maintenance/round2_province_extra.py             # бүх аймаг/дүүрэг
Орчны хувьсагч: DEADLINE (текст), OUT (Excel хадгалах хавтас), LATE_CSV (хоцорсон нэрс: school_id, level, user_id),
ONLY="12,34" (зөвхөн эдгээр аймаг).
"""
import csv
import io
import os
from collections import defaultdict

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from accounts.models import Province
from emails.html import text_email
from olympiad.management.commands.first_to_second_by_school_quota import OUR_PLACES
from olympiad.models import Award, Olympiad, ScoreSheet
from olympiad.utils.round2_quota import compute_school_quota_table
from schools.moderator import NOTICE_FROM_EMAIL, blocked_emails, norm_email, province_admins

R1 = {279: 'C', 280: 'D', 281: 'E', 282: 'F'}
LBL = {'C': 'C (5-6-р анги)', 'D': 'D (7-8-р анги)', 'E': 'E (9-10-р анги)', 'F': 'F (11-12-р анги)'}
DEADLINE = os.environ.get('DEADLINE', '12 дугаар сарын 9-ний 17:00')
TEST = os.environ.get('TEST')
APPLY = os.environ.get('APPLY') == '1'
OUT = os.environ.get('OUT', 'logs/round2_province_extra')
ONLY = {int(x) for x in os.environ.get('ONLY', '').split(',') if x.strip()}
QUOTA_URL = 'https://www.mmo.mn/olympiads/round2-quota/'
GUIDE_URL = 'https://mmo-media-545682170977-us-west-2-an.s3.us-west-2.amazonaws.com/files/202604_udirdamj.pdf'
SIG = '\n\nХүндэтгэсэн,\n\nМатематикийн олимпиадын хороо\n'
os.makedirs(OUT, exist_ok=True)

late = defaultdict(lambda: defaultdict(list))  # province_id -> school -> [(level, name)]
if os.environ.get('LATE_CSV'):
    for r in csv.DictReader(open(os.environ['LATE_CSV'])):
        late[int(r['school_id'])][r['level']].append(f"{r['name']} ({r['user_id']})")

rights = {oid: set(Award.objects.filter(olympiad_id=oid, place__in=tuple(OUR_PLACES) + ('2.1 нэмэлт эрх',)).values_list('contestant_id', flat=True))
          for oid in R1}
nm = lambda u: f'{u.last_name} {u.first_name}'.replace('\t', ' ').strip()


def fmt(x):
    return '%g' % x


def collect(p):
    """Ангилал бүрээр: оролцогчид, эрхгүй >0 оноотой сурагчид, сургуулийн квот."""
    data = {}
    for oid, lv in R1.items():
        t = compute_school_quota_table(p, Olympiad.objects.get(id=oid).next_round)
        quota = {d['school'].id: (d['total_quota'] or 0) for d in t['schools_data'] if d['school']}
        sheets = list(ScoreSheet.objects.filter(olympiad_id=oid, is_official=True, school__province=p, total__gt=0)
                      .select_related('user', 'school').order_by('-total', 'school__name'))
        have = [s for s in sheets if s.user_id in rights[oid]]
        rest = [s for s in sheets if s.user_id not in rights[oid]]
        data[lv] = dict(have=have, rest=rest, sheets=sheets, quota=quota,
                        unused=sum(max(0, q - sum(1 for s in have if s.school_id == sid)) for sid, q in quota.items()))
    return data


def by_threshold(d):
    """Босго оноо t хүртэл бууруулахад нэмэгдэх сурагчдын тоо."""
    out = []
    for t in sorted({s.total for s in d['rest']}, reverse=True):
        out.append((t, sum(1 for s in d['rest'] if s.total >= t)))
    return out


def by_school_count(d, k):
    """Сургууль бүрийн квотыг k-аар нэмэхэд (оноо тэнцвэл цөөнийг) нэмэгдэх сурагчдын тоо."""
    per = defaultdict(list)
    for s in d['sheets']:
        per[s.school_id].append(s)
    added = 0
    for sid, ss in per.items():
        n = d['quota'].get(sid, 0) + k
        tot = sorted((s.total for s in ss), reverse=True)
        sel = [s for s in ss if len(tot) <= n or s.total > tot[n]]
        added += sum(1 for s in sel if s.user_id not in rights[s.olympiad_id])
    return added


def workbook(p, data):
    wb = openpyxl.Workbook()
    bold, wrap = Font(bold=True), Alignment(wrap_text=True, vertical='top')
    fill = PatternFill('solid', fgColor='FFF2CC')

    ws = wb.active
    ws.title = 'Шийдвэр'
    ws['A1'] = f'ММО-63 II давааны I шат — {p.name}: нэмэлт оролцогчийн шийдвэр'
    ws['A1'].font = Font(bold=True, size=13)
    ws['A2'] = ('Удирдамжийн 5.7, 6.4-т заасны дагуу зохион байгуулагч босго оноог бууруулах эсвэл нэг сургуулиас '
                'оролцох сурагчийн тоог нэмэгдүүлэх замаар оролцогчийн тоог нэмж болно. Ангилал бүрд шар нүдийг бөглөнө үү. '
                '0 оноо авсан сурагч оролцох боломжгүй (4.8). Нэмэгдэх тоог «Тооцоо» хуудаснаас харна.')
    ws['A2'].alignment = wrap
    ws.merge_cells('A2:F2')
    ws.row_dimensions[2].height = 60
    ws.append([])
    ws.append(['Ангилал', 'Одоогийн оролцогч', 'Нэмэх эсэх', 'Арга', 'Утга', 'Тайлбар'])
    for c in ws[4]:
        c.font = bold
    dv1 = DataValidation(type='list', formula1='"Үгүй,Тийм"', allow_blank=True)
    dv2 = DataValidation(type='list', formula1='"Босго оноо,Сургуулиас нэмэх тоо"', allow_blank=True)
    ws.add_data_validation(dv1)
    ws.add_data_validation(dv2)
    for i, lv in enumerate('CDEF'):
        r = 5 + i
        ws.append([LBL[lv], len(data[lv]['have']), '', '', '', ''])
        for col in 'CDEF':
            ws[f'{col}{r}'].fill = fill
        dv1.add(f'C{r}')
        dv2.add(f'D{r}')
    ws['A10'] = ('«Утга»: «Босго оноо» бол хамгийн бага оноо (жишээ нь 3 — 3 ба түүнээс дээш оноотой бүх сурагч оролцоно); '
                 '«Сургуулиас нэмэх тоо» бол сургууль бүрийн квот дээр нэмэх тоо (жишээ нь 1). '
                 'Оноо тэнцсэн тохиолдолд аль цөөнийг сонгоно.')
    ws['A10'].alignment = wrap
    ws.merge_cells('A10:F10')
    ws.row_dimensions[10].height = 45
    for col, w in zip('ABCDEF', (18, 18, 13, 22, 10, 40)):
        ws.column_dimensions[col].width = w

    ws = wb.create_sheet('Тооцоо')
    ws.append(['Ангилал', 'Арга', 'Утга', 'Нэмэгдэх сурагч', 'Нийт оролцогч'])
    for c in ws[1]:
        c.font = bold
    for lv in 'CDEF':
        d = data[lv]
        n0 = len(d['have'])
        for k in (1, 2, 3):
            a = by_school_count(d, k)
            ws.append([LBL[lv], 'Сургуулиас нэмэх тоо', f'+{k}', a, n0 + a])
        for t, a in by_threshold(d):
            ws.append([LBL[lv], 'Босго оноо', f'≥ {fmt(t)}', a, n0 + a])
        ws.append([])
    for col, w in zip('ABCDE', (18, 22, 8, 16, 14)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = 'A2'

    for title, key in (('Оролцогчид', 'have'), ('Эрхгүй сурагчид (>0 оноо)', 'rest')):
        ws = wb.create_sheet(title[:31])
        ws.append(['Ангилал', 'Сургууль', 'ID', 'Овог нэр', 'Оноо'])
        for c in ws[1]:
            c.font = bold
        for lv in 'CDEF':
            for s in data[lv][key]:
                ws.append([lv, s.school.name, s.user_id, nm(s.user), s.total])
        for col, w in zip('ABCDE', (9, 40, 9, 32, 7)):
            ws.column_dimensions[col].width = w
        ws.freeze_panes = 'A2'
        ws.auto_filter.ref = ws.dimensions
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def body(p, data):
    total = sum(len(data[lv]['have']) for lv in 'CDEF')
    lines = [
        'Сайн байна уу,',
        '',
        f'ММО-63 II давааны I шатны (аймаг, дүүргийн олимпиад) оролцогчдыг 12 дугаар сарын 2-нд эцэслэж системд тусгалаа. '
        f'Танай {"дүүргээс" if "дүүрэг" in p.name else "аймгаас"} нийт {total} сурагч оролцох эрх авсан:',
    ]
    lines += [f"- {LBL[lv]}: {len(data[lv]['have'])} сурагч (ашиглагдаагүй квот {data[lv]['unused']})" for lv in 'CDEF']
    lines += [
        '',
        f'Сургууль бүрийн квот, эрх авсан сурагчдыг {QUOTA_URL} хуудаснаас, нэрсийг хавсралт Excel файлын «Оролцогчид» '
        'хуудаснаас харна уу. II давааны I шат 2027 оны 1 дүгээр сарын 14-нд болно.',
        '',
        'Нэмэлт оролцогчийн тухай',
        'Удирдамжийн 5.7, 6.4-т заасны дагуу зохион байгуулагч босго оноог бууруулах эсвэл нэг сургуулиас оролцох '
        'сурагчийн тоог нэмэгдүүлэх замаар оролцогчийн тоог нэмэх боломжтой. Ангилал бүрээр нэмэлтээр оруулах эсэхээ '
        f'хавсралт Excel файлын «Шийдвэр» хуудсанд бөглөж, {DEADLINE} цагийн дотор энэ имэйлд хариу болгон ирүүлнэ үү.',
        '- Арга бүрээр хэдэн сурагч нэмэгдэхийг «Тооцоо» хуудсанд, нэмэгдэж болох сурагчдыг «Эрхгүй сурагчид» хуудсанд гаргав.',
        '- Нэмэлт эрх нь ангилал доторх бүх сургуульд нэг ижил дүрмээр (босго оноо эсвэл сургууль бүрд нэмэх тоо) үйлчилнэ.',
        '- 0 оноо авсан сурагч оролцох боломжгүй (4.8). Оноо тэнцвэл аль цөөнийг сонгоно.',
        '- Хугацаандаа хариу ирээгүй, эсвэл «Үгүй» гэж бөглөсөн ангилалд нэмэлт оролцогч оруулахгүй.',
    ]
    lt = [(s, lv, names) for s in p_schools.get(p.id, []) for lv, names in sorted(late.get(s.id, {}).items())]
    if lt:
        lines += ['', 'Хугацаа хоцорч ирсэн нэмэлт шалгаруулалтын нэрс',
                  'Дараах сургуулиуд нэмэлт (дотоод) шалгаруулалтын нэрсийг хугацаа (12 дугаар сарын 2-ны 12:00) хоцорч, '
                  'эцсийн оролцогчдыг системд тусгасны дараа ирүүлсэн тул оруулаагүй. Оруулах эсэхийг хариундаа мэдэгдэнэ үү:']
        lines += [f'- {s.name.strip()}, {lv}: ' + ', '.join(names) for s, lv, names in lt]
    lines += ['', f'Удирдамж: {GUIDE_URL}']
    return '\n'.join(lines) + SIG


SUBJ_DL = os.environ.get('SUBJ_DL', '12 дугаар сарын 9 хүртэл')
subject = lambda p: f'ММО-63 II даваа: {p.name} — оролцогчдын дүн, нэмэлт оролцогчийн лавлагаа ({SUBJ_DL})'
fname = lambda p: f'MMO63_II_davaa_{p.id}_nemelt.xlsx'

from schools.models import School  # noqa: E402
p_schools = defaultdict(list)
for s in School.objects.filter(id__in=list(late)):
    p_schools[s.province_id].append(s)

blocked = blocked_emails()
provs = [p for p in Province.objects.all().order_by('name')
         if ScoreSheet.objects.filter(olympiad_id__in=R1, school__province=p, is_official=True).exists()
         and (not ONLY or p.id in ONLY)]
print('Аймаг/дүүрэг:', len(provs), 'хүлээн авагчгүй:', [p.name for p in provs if not province_admins(p, blocked)])


def send(p, to, subj):
    data = collect(p)
    x = workbook(p, data)
    open(os.path.join(OUT, fname(p)), 'wb').write(x)
    m = text_email(subject=subj, body=body(p, data), from_email=NOTICE_FROM_EMAIL, to=to, reply_to=[NOTICE_FROM_EMAIL])
    m.attach(fname(p), x, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    m.send()


if TEST:
    for p in [next(p for p in provs if 'аймаг' in p.name), next(p for p in provs if 'дүүрэг' in p.name)]:
        to = sorted({norm_email(u.email) for u in province_admins(p, blocked)})
        send(p, [TEST], f'[ТЕСТ → {", ".join(to)}] ' + subject(p))
        print('TEST', p.id, p.name, to)
elif APPLY:
    n = 0
    for p in provs:
        to = sorted({norm_email(u.email) for u in province_admins(p, blocked)})
        if not to:
            print('SKIP', p.id, p.name, flush=True)
            continue
        try:
            send(p, to, subject(p))
            n += 1
            print('SENT', p.id, p.name, to, flush=True)
        except Exception as e:
            print('ERR', p.id, p.name, e, flush=True)
    print('Илгээсэн', n, '/', len(provs))
else:
    p = provs[0]
    data = collect(p)
    open(os.path.join(OUT, fname(p)), 'wb').write(workbook(p, data))
    print(subject(p))
    print(body(p, data))
