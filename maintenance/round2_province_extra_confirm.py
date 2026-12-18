"""II давааны I шат: аймаг/дүүргийн нэмэлт оролцогчийн шийдвэрээр нэмэгдэх сурагчдын нэрсийг гаргаж,
мэргэжилтэнд баталгаажуулахаар илгээнэ. Зөвшөөрвөл PICKS CSV-г round2_tie_apply.py-аар олгоно.

  venv/bin/python manage.py shell < maintenance/round2_province_extra_confirm.py          # тоо, Excel, CSV (илгээхгүй)
  APPLY=1 ONLY=3,11 venv/bin/python manage.py shell < ...                                 # илгээнэ
"""
import csv
import io
import os
from collections import defaultdict

import openpyxl
from openpyxl.styles import Font

from accounts.models import Province
from emails.html import text_email
from olympiad.management.commands.first_to_second_by_school_quota import OUR_PLACES
from olympiad.models import Award, Olympiad, ScoreSheet
from olympiad.utils.round2_quota import compute_school_quota_table
from schools.moderator import NOTICE_FROM_EMAIL

R1 = {'C': 279, 'D': 280, 'E': 281, 'F': 282}
LBL = {'C': 'C (5-6-р анги)', 'D': 'D (7-8-р анги)', 'E': 'E (9-10-р анги)', 'F': 'F (11-12-р анги)'}
# province_id -> level -> ('t', босго) | ('k', сургууль бүрд нэмэх)
DEC = {
    11: {'C': ('t', 4), 'D': ('t', 4), 'E': ('t', 3), 'F': ('t', 5)},
    3: {lv: ('k', 3) for lv in 'CDEF'},
    28: {'C': ('t', 5), 'D': ('t', 4), 'E': ('t', 4), 'F': ('t', 3)},
    18: {'C': ('t', 3), 'D': ('t', 3), 'E': ('t', 2), 'F': ('k', 1)},
    30: {'C': ('t', 3), 'D': ('t', 3), 'E': ('t', 2), 'F': ('t', 2)},
    7: {lv: ('k', 2) for lv in 'CDEF'},
}
TO = {11: ['battsooj0124@gmail.com'], 3: ['mnjargall@gmail.com'], 28: ['ariunjargal36lu6@moes.edu.mn'], 18: ['saikhantsetseg9dkl@moes.edu.mn'], 30: ['urjinbadam4zfd@moes.edu.mn'], 7: ['udval8gpd@moes.edu.mn']}
CC = {28: ['batzayaa.e@gmail.com'], 30: ['t.adiyasuren115@gmail.com']}
APPLY = os.environ.get('APPLY') == '1'
TEST = os.environ.get('TEST')
if TEST:
    TO = {k: [TEST] for k in TO}
    CC = {}
ONLY = {int(x) for x in os.environ.get('ONLY', '').split(',') if x.strip()}
OUT = 'logs/round2_province_extra/confirm'
os.makedirs(OUT, exist_ok=True)
SIG = '\n\nХүндэтгэсэн,\n\nМатематикийн олимпиадын хороо\n'
rights = {lv: set(Award.objects.filter(olympiad_id=oid, place__in=tuple(OUR_PLACES) + ('2.1 нэмэлт эрх',)).values_list('contestant_id', flat=True))
          for lv, oid in R1.items()}
nm = lambda u: f'{u.last_name} {u.first_name}'.replace('\t', ' ').strip()


def rule_txt(r):
    return f'босго оноо {r[1]} ба түүнээс дээш' if r[0] == 't' else f'сургууль бүрд +{r[1]}'


def compute(p):
    res = {}
    for lv, oid in R1.items():
        r = DEC[p.id][lv]
        ties = []
        sheets = list(ScoreSheet.objects.filter(olympiad_id=oid, is_official=True, school__province=p, total__gt=0)
                      .select_related('user', 'school').order_by('school__name', '-total', 'user__last_name'))
        have = sum(1 for s in sheets if s.user_id in rights[lv])
        if r[0] == 't':
            sel = [s for s in sheets if s.total >= r[1]]
        else:
            t = compute_school_quota_table(p, Olympiad.objects.get(id=oid).next_round)
            quota = {d['school'].id: (d['total_quota'] or 0) for d in t['schools_data'] if d['school']}
            per = defaultdict(list)
            for s in sheets:
                per[s.school_id].append(s)
            sel = []
            for sid, ss in per.items():
                n = quota.get(sid, 0) + r[1]
                tot = sorted((s.total for s in ss), reverse=True)
                sel += [s for s in ss if len(tot) <= n or s.total > tot[n]]
                if len(tot) > n:
                    cut = tot[n]
                    rem = n - sum(1 for s in ss if s.total > cut or (s.total == cut and s.user_id in rights[lv]))
                    tied = sorted((s for s in ss if s.total == cut and s.user_id not in rights[lv]), key=lambda s: nm(s.user))
                    if rem > 0 and tied:
                        ties.append((ss[0].school, rem, cut, tied))
        add = [s for s in sel if s.user_id not in rights[lv]]
        add.sort(key=lambda s: (s.school.name, -s.total, nm(s.user)))
        ties.sort(key=lambda t: t[0].name)
        res[lv] = dict(rule=r, have=have, add=add, ties=ties)
    return res


def workbook(p, res):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Нэмэгдэх сурагчид'
    ws.append([f'ММО-63 II давааны I шат — {p.name}: нэмэлтээр эрх авах сурагчид'])
    ws['A1'].font = Font(bold=True, size=13)
    ws.append([])
    ws.append(['Ангилал', 'Шийдвэр', 'Сургууль', 'ID', 'Овог нэр', 'I давааны оноо'])
    for c in ws[3]:
        c.font = Font(bold=True)
    for lv in 'CDEF':
        for s in res[lv]['add']:
            ws.append([LBL[lv], rule_txt(res[lv]['rule']), s.school.name.strip(), s.user_id, nm(s.user), float(s.total)])
    for col, w in zip('ABCDEF', (16, 26, 40, 9, 32, 14)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = 'A4'
    ws.auto_filter.ref = f'A3:F{ws.max_row}'
    if any(res[lv]['ties'] for lv in 'CDEF'):
        ws2 = wb.create_sheet('Оноо тэнцсэн (сургууль сонгоно)')
        ws2.append([f'{p.name}: оноо тэнцсэний улмаас нэмэлт эрхэд багтаагүй сурагчид — сургууль дотоод шалгаруулалтаар сонгоно'])
        ws2['A1'].font = Font(bold=True, size=13)
        ws2.append([])
        ws2.append(['Ангилал', 'Сургууль', 'Сонгох тоо', 'ID', 'Овог нэр', 'I давааны оноо', 'Сонгосон (Тийм)'])
        for c in ws2[3]:
            c.font = Font(bold=True)
        for lv in 'CDEF':
            for sch, rem, cut, tied in res[lv]['ties']:
                for s in tied:
                    ws2.append([LBL[lv], sch.name.strip(), rem, s.user_id, nm(s.user), float(s.total), ''])
        for col, w in zip('ABCDEFG', (16, 40, 11, 9, 32, 14, 16)):
            ws2.column_dimensions[col].width = w
        ws2.freeze_panes = 'A4'
        ws2.auto_filter.ref = f'A3:G{ws2.max_row}'
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def body(p, res):
    word = 'дүүргийн' if 'дүүрэг' in p.name else 'аймгийн'
    A = sum(len(res[lv]['add']) for lv in 'CDEF')
    H = sum(res[lv]['have'] for lv in 'CDEF')
    lines = ['Сайн байна уу,', '',
             f'Танай {word} ирүүлсэн нэмэлт оролцогчийн шийдвэрийн дагуу ММО-63 II давааны I шатанд нэмэлтээр эрх авах '
             f'сурагчдын нэрсийг хавсралт Excel файлд гаргалаа. Нийт {A} сурагч нэмэгдэж, танай {word} оролцогч {H}-аас '
             f'{H + A} болно:', '']
    for lv in 'CDEF':
        r = res[lv]
        lines.append(f"- {LBL[lv]} ({rule_txt(r['rule'])}): {r['have']} + {len(r['add'])} = {r['have'] + len(r['add'])} сурагч")
    lines += [f'- Нийт: {H} + {A} = {H + A} сурагч', '',
              'Дүрэм ангилал доторх бүх сургуульд нэг ижил үйлчилсэн. 0 оноотой сурагч оролцохгүй (удирдамжийн 4.8).'
              + (' Сургууль бүрд нэмэхэд оноо тэнцвэл цөөнийг сонгосон.' if any(res[lv]['rule'][0] == 'k' for lv in 'CDEF') else ''),
              '']
    T = [(lv, t) for lv in 'CDEF' for t in res[lv]['ties']]
    if T:
        lines += [f'Мөн {len(T)} сургууль×ангилалд оноо тэнцсэний улмаас нэмэлт эрх бүрэн ашиглагдаагүй. Эдгээр сургууль '
                  'тэнцсэн сурагчдаас «Сонгох тоо»-нд заасан тоогоор дотоод шалгаруулалтаар сонгож болно. Тэнцсэн сурагчдыг '
                  'хавсралт файлын «Оноо тэнцсэн (сургууль сонгоно)» хуудсанд гаргасан. Сонгосон сурагчийн мөрөнд «Тийм» гэж бичээд '
                  'ирүүлнэ үү. Сонголт ирээгүй сургуульд зөвхөн эхний хуудасны сурагчид эрх авна.', '']
    lines += ['Нэрсийг шалгаад зөвшөөрч байвал энэ имэйлд хариу бичнэ үү. Зөвшөөрсөн хариу ирмэгц '
              'эрхийг системд шууд олгож, сургуулийн квотын хуудас (https://www.mmo.mn/olympiads/round2-quota/) '
              'болон сурагчдын эрхэд тусгана. Залруулах зүйл байвал хариундаа бичнэ үү.']
    return '\n'.join(lines) + SIG


for pid in DEC:
    if ONLY and pid not in ONLY:
        continue
    p = Province.objects.get(id=pid)
    res = compute(p)
    x = workbook(p, res)
    fn = f'MMO63_II_davaa_{pid}_nemelt_nersh.xlsx'
    open(os.path.join(OUT, fn), 'wb').write(x)
    with open(os.path.join(OUT, f'picks_{pid}.csv'), 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['school_id', 'level', 'user_id', 'source'])
        for lv in 'CDEF':
            for s in res[lv]['add']:
                w.writerow([s.school_id, lv, s.user_id, f'province_extra:{pid}'])
    print('==', pid, p.name, {lv: (res[lv]['have'], len(res[lv]['add'])) for lv in 'CDEF'})
    if APPLY:
        m = text_email(subject=f'ММО-63 II даваа: {p.name} — нэмэлтээр эрх авах сурагчдын нэрс (баталгаажуулах)',
                       body=body(p, res), from_email=NOTICE_FROM_EMAIL, to=TO[pid], cc=CC.get(pid, []),
                       reply_to=[NOTICE_FROM_EMAIL])
        m.attach(fn, x, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        m.send()
        print('SENT', TO[pid], CC.get(pid, []))
    elif pid == list(DEC)[0] or ONLY:
        print(body(p, res))
