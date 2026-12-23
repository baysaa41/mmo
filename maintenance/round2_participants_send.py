"""II давааны I шат (аймаг/дүүргийн олимпиад): эрх авсан сурагчдын нэрсийг ангилал бүрээр тусдаа sheet-тэй
Excel болгож аймаг/дүүргийн мэргэжилтэн, бүртгэл хариуцагчдад илгээнэ.

  python manage.py shell < maintenance/round2_participants_send.py                          # Excel үүсгэж, тоо хэвлэнэ
  TEST=me@example.com ONLY=9 python manage.py shell < maintenance/round2_participants_send.py  # тест
  APPLY=1 python manage.py shell < maintenance/round2_participants_send.py                  # бүгдэд
"""
import io
import os

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from accounts.models import Province
from emails.html import text_email
from olympiad.management.commands.first_to_second_by_school_quota import OUR_PLACES
from olympiad.models import Award, ScoreSheet
from schools.moderator import NOTICE_FROM_EMAIL, blocked_emails, norm_email, province_admins

R1 = {279: 'C', 280: 'D', 281: 'E', 282: 'F'}
LBL = {'C': 'C (5-6-р анги)', 'D': 'D (7-8-р анги)', 'E': 'E (9-10-р анги)', 'F': 'F (11-12-р анги)'}
PLACES = tuple(OUR_PLACES) + ('2.1 нэмэлт эрх',)
TEST = os.environ.get('TEST')
APPLY = os.environ.get('APPLY') == '1'
OUT = os.environ.get('OUT', 'logs/round2_participants')
ONLY = {int(x) for x in os.environ.get('ONLY', '').split(',') if x.strip()}
XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
COLS = (('№', 5), ('ID', 9), ('Овог', 20), ('Нэр', 20), ('Анги', 9), ('Сургууль', 42), ('I давааны оноо', 10))
os.makedirs(OUT, exist_ok=True)
rights = {oid: set(Award.objects.filter(olympiad_id=oid, place__in=PLACES).values_list('contestant_id', flat=True))
          for oid in R1}
clean = lambda x: ' '.join(str(x or '').split())


def collect(p):
    """Сургууль нь I даваанд оролцсон сургууль (ScoreSheet.school); сургууль, овог нэрээр эрэмбэлнэ."""
    data = {}
    for oid, lv in R1.items():
        sheets = ScoreSheet.objects.filter(olympiad_id=oid, is_official=True, school__province=p,
                                           user_id__in=rights[oid]).select_related('user__data__grade', 'school')
        rows = []
        for s in sheets:
            grade = s.user.data.grade
            rows.append((s.user_id, clean(s.user.last_name), clean(s.user.first_name),
                         clean(grade), clean(s.school.name), s.total))
        data[lv] = sorted(rows, key=lambda r: (r[4].lower(), r[1].lower(), r[2].lower()))
    return data


def workbook(p, data):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    side = Side(style='thin', color='BFBFBF')
    border = Border(left=side, right=side, top=side, bottom=side)
    for lv in 'CDEF':
        ws = wb.create_sheet(LBL[lv])
        ws['A1'] = f'ММО-63, II давааны I шат — {p.name}, {LBL[lv]}: {len(data[lv])} сурагч'
        ws['A1'].font = Font(bold=True, size=13)
        for i, (h, w) in enumerate(COLS, 1):
            c = ws.cell(3, i, h)
            c.font, c.border = Font(bold=True), border
            c.fill = PatternFill('solid', fgColor='D9E2F3')
            c.alignment = Alignment(wrap_text=True, vertical='center', horizontal='center')
            ws.column_dimensions[get_column_letter(i)].width = w
        for n, r in enumerate(data[lv], 1):
            for i, v in enumerate((n, *r), 1):
                c = ws.cell(3 + n, i, v)
                c.border = border
                if i == 6:
                    c.alignment = Alignment(wrap_text=True, vertical='top')
        ws.freeze_panes = 'A4'
        ws.auto_filter.ref = f'A3:{get_column_letter(len(COLS))}{3 + len(data[lv])}'
        ws.print_title_rows = '3:3'
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        ws.sheet_properties.pageSetUpPr = openpyxl.worksheet.properties.PageSetupProperties(fitToPage=True)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def body(p, data):
    where = 'дүүргээс' if 'дүүрэг' in p.name else 'аймгаас'
    return '\n'.join([
        'Сайн байна уу,', '',
        f'ММО-63 II давааны I шатанд (аймаг, дүүргийн олимпиад) танай {where} оролцох эрх авсан '
        f'{sum(map(len, data.values()))} сурагчийн нэрсийг хавсаргав. Excel файлд ангилал бүр тусдаа хуудастай:',
        '', *[f'- {LBL[lv]}: {len(data[lv])} сурагч' for lv in 'CDEF'], '',
        'Нэрсийг сургуулиар эрэмбэлсэн бөгөөд сурагч бүрийн ID, анги, I давааны оноог оруулсан. Сургуулийн квотоор '
        'болон нэмэлтээр эрх авсан сурагчид бүгд багтсан.', '',
        'Жагсаалтад алдаа, зөрүү байвал сурагчийн ID-г дурдаж энэ имэйлд хариу бичнэ үү.', '',
        'Хүндэтгэсэн,', '', 'Математикийн олимпиадын хороо', ''])


blocked = blocked_emails()
total = 0
for p in Province.objects.order_by('id'):
    if ONLY and p.id not in ONLY:
        continue
    data = collect(p)
    n = sum(map(len, data.values()))
    if not n:
        continue
    total += n
    to = sorted({norm_email(u.email) for u in province_admins(p, blocked)})
    name = f'MMO63_II_davaa_{p.id}_oroltsogchid.xlsx'
    x = workbook(p, data)
    with open(os.path.join(OUT, name), 'wb') as f:
        f.write(x)
    print(p.id, p.name, {lv: len(data[lv]) for lv in 'CDEF'}, n, to, flush=True)
    if not (TEST or APPLY):
        continue
    if not TEST and not to:
        print('  SKIP: хүлээн авагчгүй', flush=True)
        continue
    try:
        m = text_email(subject=('[ТЕСТ] ' if TEST else '') + f'ММО-63 II даваа: {p.name} — оролцох эрх авсан сурагчдын нэрс',
                       body=body(p, data), from_email=NOTICE_FROM_EMAIL, to=[TEST] if TEST else to,
                       reply_to=[NOTICE_FROM_EMAIL])
        m.attach(name, x, XLSX)
        m.send()
        print('  SENT', [TEST] if TEST else to, flush=True)
    except Exception as e:
        print('  ERR', e, flush=True)
print('Нийт', total)
