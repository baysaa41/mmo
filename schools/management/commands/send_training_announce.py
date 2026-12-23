"""
Олимпиадын бэлтгэл сургалтын (mathminds.club клуб, 6 сар 50 000₮) зар — ММО-63 II даваанд эрх авсан
C, D ангиллын (Round2_Olympiad_287/288), ӨӨРИЙН имэйлтэй (хаяг нь ганц идэвхтэй аккаунттай) сурагчдад.
Илгээгч: baysa@mmo.mn (хэрэглэгчийн 2026-12-15 шийдвэр).

Хасна: хар жагсаалт (bounce/complaint/SES suppression), unsubscribe, UserMeta.wants_mathminds=False,
@mmo.mn, өмнөх logs/training_announce_*.csv-д «sent» болсон хаяг.

Сегмент (дараалал нь давалгааны дараалал):
  interested — wants_mathminds=True (мэдээлэл авахыг хүссэн)
  active     — 2026-09-01-ээс хойш нэвтэрсэн/идэвхтэй
  rest       — бусад

Анхдагчаар юу ч илгээхгүй — тоо ба жишээ харуулна.
  python manage.py send_training_announce
  python manage.py send_training_announce --test-email baysa.edu@gmail.com
  python manage.py send_training_announce --segment interested --send

--provinces: аймаг/дүүргийн мэргэжилтнүүдэд (province_admins) аймгийн C/D тоо, сургуулийн багцын үнэ,
«сургуулиудад түгээнэ үү» хүсэлттэй. Лог: logs/training_province_*.csv.
--schools: сургуулийн удирдлагад (School.manager; хүрэхгүй бол бүртгэгч багш) эрх авсан сурагчдын нэрс,
бусад сурагчдад нээлттэй, багцын үнэ (5+ 40 000₮, 10+ 35 000₮), жагсаалт → нэхэмжлэх → элсүүлэх. Лог: logs/training_school_*.csv.
  python manage.py send_training_announce --provinces|--schools [--test-email ...|--send]
"""
import csv
import glob
import os
import time
from collections import Counter, defaultdict
from datetime import datetime

from django.conf import settings
from django.contrib.auth.models import User
from django.core.mail import EmailMultiAlternatives, get_connection
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count
from django.db.models.functions import Lower
from django.urls import reverse
from django.utils import timezone

from emails.html import text_to_html
from schools import round1_links as links
from schools.campaign_blacklist import campaign_blocked_emails
from schools.management.commands.send_round1_info import display_name
from accounts.models import Province
from schools.models import School
from schools.moderator import blocked_emails, email_problem, norm_email, province_admins

FROM_EMAIL = 'baysa@mmo.mn'
SUBJECT = 'Аймаг, дүүргийн олимпиадад бэлтгэх сургалт'
LOG_GLOB = 'training_announce_*.csv'
GROUPS = {'Round2_Olympiad_287': 'C (5–6-р анги)', 'Round2_Olympiad_288': 'D (7–8-р анги)'}
ACTIVE_SINCE = timezone.make_aware(datetime(2026, 9, 1))
SEGMENTS = ('interested', 'active', 'rest')
UTM = 'utm_source=mmo_email&utm_campaign=olymp_prep'
PRODUCT_URL = f'https://mathminds.club/products/f5a2cd46-3699-4c29-9667-55b204f01eac?{UTM}'
PROGRAM_PDF = os.path.expanduser('~/projects/olympiad-prep/hutulbur.pdf')
PROGRAM_NAME = 'MathMinds_olimpiadyn_beltgel_hutulbur.pdf'
VIDEO_URL = f'https://board.mathminds.club/?lesson=promo/week02&watch=1&{UTM}'

BODY = """Сайн байна уу, {name}!

Та ММО-63-ын II даваанд (аймаг, дүүргийн олимпиад, 2027 оны 1 дүгээр сарын 14) {category} ангилалд эрх авсанд баяр хүргэе.

Аймаг, дүүргийн олимпиадад шалгарсан сурагчдад зориулсан «Олимпиадын бэлтгэл» онлайн сургалт эхэлж байна:

- Одооноос 1 дүгээр сарын 14 хүртэл: танилцуулах сургалтууд болон өмнөх жилүүдийн аймаг, дүүргийн олимпиадын (II давааны) бодлогын анализ.
- 2027 оноос үндсэн сургалт хөтөлбөрийн дагуу: 34 хичээл, 7 хоногт 2 хичээл: тооны онол, алгебр, геометр, комбинаторикийн үндэс, олимпиадын бодлого бодох арга.
- Бие даан бодох бодлого, гэрийн даалгавар, шалгах тест. Самбарын хичээлийг хүссэн үедээ дахин үзэж болно.
- 7 хоног бүр багштай онлайн уулзалт (бичлэгийг хадгална).
- Багш: Б. Батбаясгалан (Математикийн олимпиадын хороо), С. Манлай (2026 оны улсын аварга, ОУМО-ын мөнгө, хүрэл медальтан).

Төлбөр: 6 сарын гишүүнчлэл нийт 50 000₮ (сар бүр биш, нэг удаа төлнө). Төлбөр төлмөгц сургалтын клубт автоматаар элсэнэ.
Аймаг, дүүргийн олимпиадад эрх авсан сурагчид сургуулиараа хамт бүртгүүлбэл хөнгөлөлттэй: нэг сургуулиас эрх авсан 5–9 сурагч бол 40 000₮, 10 ба түүнээс дээш бол 35 000₮. Энэ талаар сургуулийнхаа удирдлага, багшаас лавлаарай.
QPay-ээр төлөхөд хүндрэлтэй, эсвэл сургуулиараа хамт бүртгүүлэх бол энэ имэйлд хариу бичих эсвэл 96660036 утсаар холбогдоорой.
Хэрэв та өөрөө бүртгүүлсний дараа сургууль тань багцын хөнгөлөлтөд хамрагдвал танд цахим ном зэрэг өөр урамшуулал олгоно.
Сургалтад эрх аваагүй сурагчид болон математикийн багш нар ч хамрагдаж болно (тэдэнд хөнгөлөлт хамаарахгүй).

Сургалтын зорилго нь олимпиадад бэлтгэх боломжийг бүх сурагчдад тэгш, хүртээмжтэй болгох юм. Төлбөр төлөх боломжгүй сурагчийг анги удирдсан багш эсвэл сургуулийн тодорхойлолтын дагуу төлбөрөөс чөлөөлөх боломжтой. Тодорхойлолтыг baysa@mmo.mn хаягаар ирүүлнэ.

Хөтөлбөрийг хавсралт PDF-ээс үзнэ үү.

Танилцуулга видео (2 минут):
{video}

Бүртгүүлэх: mathminds.club-д имэйлээрээ шинээр бүртгүүлэх, эсвэл mmo.mn-ийн бүртгэлээрээ нэвтэрч болно:
{product}

Асуулт байвал энэ имэйлд хариу бичих эсвэл 96660036 утсаар холбогдоорой.

Хүндэтгэсэн,
Б. Батбаясгалан

---
Ийм мэдээлэл авахыг хүсэхгүй бол: {unsubscribe}
"""


PACKAGE = """Төлбөр: 6 сарын гишүүнчлэл нийт 50 000₮ (сар бүр биш, нэг удаа төлнө).
Сургуулийн багцын хөнгөлөлт зөвхөн аймаг, дүүргийн олимпиадад (ММО-63 II даваа) эрх авсан сурагчдад хамаарна:
- нэг сургуулиас эрх авсан 5–9 сурагч хамт бүртгүүлбэл 40 000₮ / сурагч
- 10 ба түүнээс дээш бол 35 000₮ / сурагч
Бусад сурагчдын төлбөр 50 000₮.

Сургалтын зорилго нь олимпиадад бэлтгэх боломжийг бүх сурагчдад тэгш, хүртээмжтэй болгох юм. Төлбөр төлөх боломжгүй сурагчийг анги удирдсан багш эсвэл сургуулийн тодорхойлолтын дагуу төлбөрөөс чөлөөлөх боломжтой. Тодорхойлолтыг baysa@mmo.mn хаягаар ирүүлнэ."""

COURSE = """- Одооноос 1 дүгээр сарын 14 хүртэл: танилцуулах сургалтууд болон өмнөх жилүүдийн аймаг, дүүргийн олимпиадын (II давааны) бодлогын анализ.
- 2027 оноос үндсэн сургалт хөтөлбөрийн дагуу: 34 хичээл, 7 хоногт 2 хичээл: тооны онол, алгебр, геометр, комбинаторикийн үндэс, олимпиадын бодлого бодох арга.
- Бие даан бодох бодлого, гэрийн даалгавар, шалгах тест. Самбарын хичээлийг хүссэн үедээ дахин үзэж болно.
- 7 хоног бүр багштай онлайн уулзалт (бичлэгийг хадгална).
- Багш: Б. Батбаясгалан (Математикийн олимпиадын хороо), С. Манлай (2026 оны улсын аварга, ОУМО-ын мөнгө, хүрэл медальтан).
- Хугацаа: 6 сар."""

ORG = {
    'province': {
        'log': 'training_province_*.csv', 'prefix': 'training_province',
        'subject': 'Олимпиадын бэлтгэл сургалт — {target} (мэргэжилтэнд)',
        'body': """Сайн байна уу?

ММО-63-ын II даваанд (2027 оны 1 дүгээр сарын 14) {target}: C (5–6-р анги) ангилалд {c}, D (7–8-р анги) ангилалд {d} сурагч эрх авлаа.

Эдгээр сурагчдад, мөн олимпиадад бэлтгэх хүсэлтэй бусад сурагчдад зориулсан «Олимпиадын бэлтгэл» онлайн сургалт эхэлж байна:
{course}

{package}

Сургалтад олон сурагч хамрагдах тусам бид илүү их контент хүргэх боломжтой болно: онлайн уулзалтын тоо, зочин багш, нэмэлт бодлого, материал нэмэгдэнэ. Мөн сургалтад хамгийн идэвхтэй оролцсон нэг аймаг, дүүрэгт аймаг, дүүргийн олимпиадаа зохион байгуулахад дэмжлэг үзүүлэх боломжтой: сурагчдын бодолтын материалыг mathminds.club-д байршуулах, онлайн засалт хийх. Бусад аймаг, дүүрэгтэй ийм дэмжлэгийг тусдаа багцаар гэрээ байгуулж үзүүлэх боломжтой.

Сургуулиуд сурагчдынхаа жагсаалтыг (mmo.mn ID эсвэл нэр, анги) энэ хаягаар ирүүлбэл нэхэмжлэх илгээж, төлбөр орсны дараа сурагчдыг сургалтад элсүүлнэ. Харьяа сургуулиудын удирдлагад бид тус тусад нь мэдээлэл илгээж байна.

Хөтөлбөрийг хавсралт PDF-ээс үзнэ үү.

Танилцуулга видео (2 минут):
{video}

Сургууль, математикийн багш нартаа энэ мэдээллийг түгээж өгвөл бид их баярлах болно. Асуулт байвал энэ имэйлд хариу бичээрэй.

Хүндэтгэсэн,
Б. Батбаясгалан
""",
    },
    'school': {
        'log': 'training_school_*.csv', 'prefix': 'training_school',
        'subject': 'Олимпиадын бэлтгэл сургалт — {target}',
        'body': """Сайн байна уу?

ММО-63-ын II даваанд (аймаг, дүүргийн олимпиад, 2027 оны 1 дүгээр сарын 14) танай сургуулиас ({target}) C, D ангилалд {n} сурагч эрх авсанд баяр хүргэе.

Аймаг, дүүргийн олимпиадад бэлтгэх «Олимпиадын бэлтгэл» онлайн сургалт эхэлж байна. Сургалт эрх авсан сурагчдаас гадна олимпиадад бэлтгэх хүсэлтэй бусад сурагчдад ч нээлттэй (бусад сурагчдад хөнгөлөлт хамаарахгүй).
{course}

{package}

Сургалтад олон сурагч хамрагдах тусам бид илүү их контент хүргэх боломжтой болно: онлайн уулзалтын тоо, зочин багш, нэмэлт бодлого, материал нэмэгдэнэ.

Сургуулиараа бүртгүүлэх:
1. Сурагчдын жагсаалтыг (mmo.mn ID эсвэл овог нэр, анги) энэ имэйлд хариу болгон ирүүлнэ.
2. Бид эрх авсан сурагчдын тоогоор хөнгөлөлтийг тооцож нэхэмжлэх илгээнэ.
3. Төлбөр орсны дараа сурагч бүрийг сургалтад элсүүлж, нэвтрэх зааврыг илгээнэ (mmo.mn-ийн бүртгэлээрээ нэвтэрнэ).

Сурагч ганцаараа бүртгүүлэх бол: {product}

Хөтөлбөрийг хавсралт PDF-ээс үзнэ үү.

Танилцуулга видео (2 минут):
{video}

Асуулт байвал энэ имэйлд хариу бичээрэй.

Хүндэтгэсэн,
Б. Батбаясгалан
""",
    },
}


SHARED_LOG = 'training_shared_*.csv'
SHARED_BODY = """Сайн байна уу?

Энэ имэйл хаягаар mmo.mn-д бүртгэлтэй дараах {who} ММО-63-ын II даваанд (аймаг, дүүргийн олимпиад, 2027 оны 1 дүгээр сарын 14) эрх авсанд баяр хүргэе:
{students}

Аймаг, дүүргийн олимпиадад шалгарсан сурагчдад зориулсан «Олимпиадын бэлтгэл» онлайн сургалт эхэлж байна:
{course}

{package}

Бүртгүүлэх: сурагч бүр mathminds.club-д mmo.mn-ийн өөрийн бүртгэлээрээ нэвтэрч, эсвэл өөр имэйлээр шинээр бүртгүүлнэ:
{product}
Олон сурагчийг хамт бүртгүүлэх бол сурагчдын нэрсийг энэ имэйлд хариу болгон ирүүлбэл нэхэмжлэх илгээж, төлбөр орсны дараа сургалтад элсүүлнэ.
QPay-ээр төлөхөд хүндрэлтэй бол энэ имэйлд хариу бичих эсвэл 96660036 утсаар холбогдоорой.

Хөтөлбөрийг хавсралт PDF-ээс үзнэ үү.

Танилцуулга видео (2 минут):
{video}

Асуулт байвал энэ имэйлд хариу бичих эсвэл 96660036 утсаар холбогдоорой.

Хүндэтгэсэн,
Б. Батбаясгалан

---
Ийм мэдээлэл авахыг хүсэхгүй бол: {unsubscribe}
"""


def attach_program(msg):
    with open(PROGRAM_PDF, 'rb') as f:
        msg.attach(PROGRAM_NAME, f.read(), 'application/pdf')
    return msg


class Command(BaseCommand):
    help = 'Олимпиадын бэлтгэл сургалтын зарыг II даваанд эрх авсан C, D ангиллын сурагчдад илгээнэ.'

    def add_arguments(self, parser):
        parser.add_argument('--segment', choices=SEGMENTS, help='Зөвхөн энэ сегмент')
        parser.add_argument('--limit', type=int, help='Дээд тал нь N имэйл')
        parser.add_argument('--skip-log', nargs='+', default=[], help='Нэмэлт лог — «sent» хаягуудад илгээхгүй')
        parser.add_argument('--no-ses', action='store_true', help='SES suppression-ийг уншихгүй (зөвхөн dry-run-д)')
        parser.add_argument('--test-email', help='C, D тус бүрийн нэг жишээг энэ хаяг руу [ТЕСТ] гарчигтай илгээнэ')
        parser.add_argument('--send', action='store_true', help='Бодитоор илгээнэ')
        parser.add_argument('--yes', action='store_true', help='--send үед баталгаажуулалт асуухгүй')
        parser.add_argument('--rate', type=float, default=5, help='Секундэд илгээх дээд тоо')
        parser.add_argument('--show', type=int, default=1, help='Урьдчилан харах жишээний тоо')
        parser.add_argument('--provinces', action='store_true', help='Аймаг/дүүргийн мэргэжилтнүүдэд илгээнэ')
        parser.add_argument('--schools', action='store_true', help='Сургуулийн удирдлагад илгээнэ')
        parser.add_argument('--shared', action='store_true',
                            help='Олон аккаунттай (хуваалцсан) хаягт: хаяг бүрт нэг имэйл, эрх авсан сурагчдын нэрсээр')

    # -------------------------------------------------------------- audience

    def _log_dir(self):
        return os.path.join(settings.BASE_DIR, 'logs')

    def _already_sent(self, extra):
        sent = set()
        for path in glob.glob(os.path.join(self._log_dir(), LOG_GLOB)) + list(extra):
            with open(path, newline='', encoding='utf-8-sig') as f:
                sent |= {norm_email(r['email']) for r in csv.DictReader(f) if r['status'] == 'sent'}
        return sent

    def _audience(self, opts):
        """[(segment, email, user, category)] — сегментийн дарааллаар, дотроо id-аар."""
        from emails.models import EmailUnsubscribe
        excluded = campaign_blocked_emails(with_ses=not opts['no_ses'])
        excluded |= {norm_email(e) for e in EmailUnsubscribe.objects.values_list('email', flat=True)}
        excluded |= self._already_sent(opts['skip_log'])
        per_email = dict(User.objects.filter(is_active=True).exclude(email='').annotate(e=Lower('email'))
                         .values('e').annotate(n=Count('id')).values_list('e', 'n'))
        stats = Counter()
        rows = []
        seen = set()
        for gname, category in GROUPS.items():
            qs = (User.objects.filter(groups__name=gname, is_active=True)
                  .select_related('data').order_by('id'))
            for u in qs:
                e = norm_email(u.email or '')
                m = getattr(u, 'data', None)
                if u.pk in seen:
                    continue
                seen.add(u.pk)
                if not e or '@' not in e or e.endswith('@mmo.mn'):
                    stats['no_email'] += 1
                elif per_email.get(e, 0) != 1:
                    stats['shared_email'] += 1
                elif e in excluded:
                    stats['excluded'] += 1
                elif m is not None and m.wants_mathminds is False:
                    stats['opted_out'] += 1
                else:
                    if m is not None and m.wants_mathminds:
                        seg = 'interested'
                    elif (u.last_login and u.last_login >= ACTIVE_SINCE) or \
                            (m is not None and m.last_activity and m.last_activity >= ACTIVE_SINCE):
                        seg = 'active'
                    else:
                        seg = 'rest'
                    rows.append((seg, e, u, category))
        rows.sort(key=lambda r: SEGMENTS.index(r[0]))
        return rows, stats

    # --------------------------------------------------------------- message

    def _message(self, user, category, token_uid):
        site = settings.SITE_URL.rstrip('/')
        unsubscribe = f'{site}{reverse("round1_unsubscribe", args=[links.token_for_uid(token_uid)])}'
        body = BODY.format(name=display_name(user), category=category, video=VIDEO_URL,
                           product=PRODUCT_URL, unsubscribe=unsubscribe)
        return body, unsubscribe

    def _email(self, to, body, unsubscribe, subject=SUBJECT):
        msg = EmailMultiAlternatives(
            subject=subject, body=body, from_email=f'Б. Батбаясгалан <{FROM_EMAIL}>', to=[to], reply_to=[FROM_EMAIL],
            headers={'List-Unsubscribe': f'<{unsubscribe}>', 'List-Unsubscribe-Post': 'List-Unsubscribe=One-Click'})
        msg.attach_alternative(text_to_html(body), 'text/html')
        return attach_program(msg)

    # ---------------------------------------------------------------- output

    def handle(self, *args, **opts):
        if opts['shared']:
            return self._handle_shared(opts)
        if opts['provinces'] or opts['schools']:
            return self._handle_org('province' if opts['provinces'] else 'school', opts)
        rows, stats = self._audience(opts)
        seg_count = Counter(r[0] for r in rows)
        self.stdout.write(self.style.MIGRATE_HEADING(
            f'{SUBJECT} | илгээгч: {FROM_EMAIL}\n'
            f'  Илгээж болох: {len(rows)} ({", ".join(f"{s} {seg_count[s]}" for s in SEGMENTS)})\n'
            f'  Хассан: {dict(stats)}'))
        if opts['test_email']:
            return self._send_test(opts['test_email'], rows)
        if opts['segment']:
            rows = [r for r in rows if r[0] == opts['segment']]
        if opts['limit']:
            rows = rows[:opts['limit']]
        self.stdout.write(f'  Энэ удаа: {len(rows)}')
        if opts['send']:
            return self._send_all(rows, opts)
        for seg, e, u, cat in rows[:opts['show']]:
            body, _ = self._message(u, cat, u.pk)
            self.stdout.write('=' * 72 + f'\nTo: {e} [{seg}]\nSubject: {SUBJECT}\n' + '-' * 72 + f'\n{body}')
        self.stdout.write(self.style.WARNING('Юу ч илгээгээгүй. --test-email эсвэл --send ашиглана уу.'))

    def _send_test(self, to, rows):
        """C, D тус бүрийн эхний сурагчийн нэрээр; unsubscribe холбоос нь тест хаягийн өөрийн аккаунтынх."""
        own = links.accounts_for_email(to).first()
        if not own:
            raise CommandError(f'{to} хаягтай идэвхтэй аккаунт алга — тест илгээхгүй (бусдын токен ашиглахгүй).')
        for cat in GROUPS.values():
            sample = next((r for r in rows if r[3] == cat), None)
            if not sample:
                continue
            body, unsub = self._message(sample[2], cat, own.pk)
            self._email(to, body, unsub, f'[ТЕСТ {cat[0]}] {SUBJECT}').send()
            self.stdout.write(self.style.SUCCESS(f'Тест {cat} → {to} (жишээ: u{sample[2].pk}). Лог бичигдээгүй.'))

    def _send_all(self, rows, opts):
        if not rows:
            self.stdout.write('Илгээх имэйл алга.')
            return
        if not opts['yes'] and input(f'{len(rows)} имэйлийг {FROM_EMAIL} хаягаас илгээх үү? [yes/no]: ').strip().lower() != 'yes':
            self.stdout.write('Цуцаллаа.')
            return
        os.makedirs(self._log_dir(), exist_ok=True)
        log_path = os.path.join(self._log_dir(), f'training_announce_{timezone.localtime():%Y%m%d_%H%M%S}.csv')
        interval = 1 / opts['rate'] if opts['rate'] > 0 else 0
        sent = failed = 0
        connection = get_connection()
        with open(log_path, 'w', newline='', encoding='utf-8') as f:
            log = csv.writer(f)
            log.writerow(['email', 'user_id', 'segment', 'category', 'status', 'message_id', 'error', 'time'])
            for i, (seg, e, u, cat) in enumerate(rows, 1):
                body, unsub = self._message(u, cat, u.pk)
                msg = self._email(e, body, unsub)
                msg.connection = connection
                try:
                    msg.send()
                    status = getattr(msg, 'anymail_status', None)
                    log.writerow([e, u.pk, seg, cat[0], 'sent', getattr(status, 'message_id', '') or '', '',
                                  timezone.now().isoformat()])
                    sent += 1
                except Exception as exc:
                    log.writerow([e, u.pk, seg, cat[0], 'failed', '', str(exc)[:300], timezone.now().isoformat()])
                    failed += 1
                f.flush()
                if i % 100 == 0:
                    self.stdout.write(f'  {i}/{len(rows)}...')
                time.sleep(interval)
        self.stdout.write(self.style.SUCCESS(f'Илгээсэн: {sent}, алдаа: {failed}. Лог: {log_path}'))

    # ------------------------------------------------- provinces / schools

    def _qualified(self):
        """[(user, category_letter)] — C, D-д эрх авсан идэвхтэй сурагчид."""
        out = []
        for gname, cat in GROUPS.items():
            for u in (User.objects.filter(groups__name=gname, is_active=True)
                      .select_related('data').order_by('last_name', 'first_name')):
                out.append((u, cat[0]))
        return out

    def _org_messages(self, kind):
        cfg = ORG[kind]
        sent = set()
        for path in glob.glob(os.path.join(self._log_dir(), cfg['log'])):
            with open(path, newline='', encoding='utf-8-sig') as f:
                sent |= {(norm_email(r['email']), r['target_id']) for r in csv.DictReader(f) if r['status'] == 'sent'}
        blocked = blocked_emails() | campaign_blocked_emails()
        by_target = defaultdict(list)
        for u, cat in self._qualified():
            m = getattr(u, 'data', None)
            tid = (m.province_id if kind == 'province' else m.school_id) if m else None
            if tid:
                by_target[tid].append((u, cat))
        base = {'course': COURSE, 'package': PACKAGE, 'video': VIDEO_URL, 'product': PRODUCT_URL}
        out, missing = [], []
        if kind == 'province':
            for p in Province.objects.filter(id__in=by_target).order_by('id'):
                lst = by_target[p.id]
                ctx = {**base, 'target': p.name, 'c': sum(c == 'C' for _u, c in lst), 'd': sum(c == 'D' for _u, c in lst)}
                admins = sorted(province_admins(p, blocked), key=lambda u: u.pk)
                if not admins:
                    missing.append(p.name)
                for a in admins:
                    out.append((norm_email(a.email), p.id, p.name, ctx))
        else:
            for sch in School.objects.filter(id__in=by_target).select_related('manager', 'user').order_by('id'):
                lst = by_target[sch.id]
                to = None
                for cand in (sch.manager, sch.user):  # удирдлага; хүрэхгүй бол бүртгэгч багш
                    e = norm_email(cand.email) if cand and cand.email else ''
                    if e and e not in blocked and email_problem(cand, blocked) is None:
                        to = e
                        break
                if not to:
                    missing.append(sch.name)
                    continue
                out.append((to, sch.id, sch.name, {**base, 'target': sch.name, 'n': len(lst)}))
        msgs = []
        for e, tid, name, ctx in out:
            if (e, str(tid)) in sent or any(m['email'] == e and m['target_id'] == tid for m in msgs):
                continue
            msgs.append({'email': e, 'target_id': tid, 'subject': cfg['subject'].format(target=name),
                         'body': cfg['body'].format(**ctx)})
        return msgs, missing

    def _org_email(self, m, to, subject=None):
        msg = EmailMultiAlternatives(subject=subject or m['subject'], body=m['body'],
                                     from_email=f'Б. Батбаясгалан <{FROM_EMAIL}>', to=[to], reply_to=[FROM_EMAIL])
        msg.attach_alternative(text_to_html(m['body']), 'text/html')
        return attach_program(msg)

    def _handle_org(self, kind, opts):
        msgs, missing = self._org_messages(kind)
        self.stdout.write(self.style.MIGRATE_HEADING(
            f'{kind}: {len(msgs)} имэйл, {len({m["email"] for m in msgs})} хаяг, '
            f'{len({m["target_id"] for m in msgs})} {"аймаг/дүүрэг" if kind == "province" else "сургууль"}; '
            f'хаяг олдоогүй: {len(missing)}'))
        if opts['limit']:
            msgs = msgs[:opts['limit']]
        if opts['test_email']:
            for m in msgs[:opts['show']]:
                self._org_email(m, opts['test_email'], '[ТЕСТ] ' + m['subject']).send()
                self.stdout.write(self.style.SUCCESS(f'Тест ({m["subject"]}) → {opts["test_email"]}. Лог бичигдээгүй.'))
            return
        if not opts['send']:
            for m in msgs[:opts['show']]:
                self.stdout.write('=' * 72 + f'\nTo: {m["email"]}\nSubject: {m["subject"]}\n' + '-' * 72 + f'\n{m["body"]}')
            self.stdout.write(self.style.WARNING('Юу ч илгээгээгүй.'))
            return
        if not opts['yes'] and input(f'{len(msgs)} имэйл илгээх үү? [yes/no]: ').strip().lower() != 'yes':
            return
        log_path = os.path.join(self._log_dir(), f'{ORG[kind]["prefix"]}_{timezone.localtime():%Y%m%d_%H%M%S}.csv')
        connection = get_connection()
        interval = 1 / opts['rate'] if opts['rate'] > 0 else 0
        sent = failed = 0
        with open(log_path, 'w', newline='', encoding='utf-8') as f:
            log = csv.writer(f)
            log.writerow(['email', 'target_id', 'status', 'message_id', 'error', 'time'])
            for m in msgs:
                msg = self._org_email(m, m['email'])
                msg.connection = connection
                try:
                    msg.send()
                    status = getattr(msg, 'anymail_status', None)
                    log.writerow([m['email'], m['target_id'], 'sent', getattr(status, 'message_id', '') or '', '',
                                  timezone.now().isoformat()])
                    sent += 1
                except Exception as exc:
                    log.writerow([m['email'], m['target_id'], 'failed', '', str(exc)[:300], timezone.now().isoformat()])
                    failed += 1
                f.flush()
                time.sleep(interval)
        self.stdout.write(self.style.SUCCESS(f'Илгээсэн: {sent}, алдаа: {failed}. Лог: {log_path}'))

    # ------------------------------------------------------ shared addresses

    def _shared_messages(self, opts):
        """Нэг имэйлийг олон аккаунт хуваалцдаг хаяг бүрт нэг имэйл — тухайн хаягийн C/D эрх авсан сурагчдын жагсаалттай.
        Хасна: хар жагсаалт, unsubscribe, аль хэдийн training_announce/school/province/shared имэйл авсан хаяг,
        wants_mathminds=False сурагч."""
        from emails.models import EmailUnsubscribe
        excluded = campaign_blocked_emails(with_ses=not opts['no_ses'])
        excluded |= {norm_email(e) for e in EmailUnsubscribe.objects.values_list('email', flat=True)}
        for pattern in (LOG_GLOB, SHARED_LOG, ORG['school']['log'], ORG['province']['log']):
            for path in glob.glob(os.path.join(self._log_dir(), pattern)):
                with open(path, newline='', encoding='utf-8-sig') as f:
                    excluded |= {norm_email(r['email']) for r in csv.DictReader(f) if r['status'] == 'sent'}
        per_email = dict(User.objects.filter(is_active=True).exclude(email='').annotate(e=Lower('email'))
                         .values('e').annotate(n=Count('id')).values_list('e', 'n'))
        by_email = defaultdict(dict)
        stats = Counter()
        for gname, category in GROUPS.items():
            for u in (User.objects.filter(groups__name=gname, is_active=True)
                      .select_related('data', 'data__school').order_by('last_name', 'first_name')):
                e = norm_email(u.email or '')
                if not e or '@' not in e or e.endswith('@mmo.mn') or per_email.get(e, 0) == 1:
                    continue
                m = getattr(u, 'data', None)
                if e in excluded:
                    stats['excluded_students'] += 1
                elif m is not None and m.wants_mathminds is False:
                    stats['opted_out'] += 1
                else:
                    by_email[e].setdefault(u.pk, (u, category))
        msgs = []
        for e, studs in by_email.items():
            lst = list(studs.values())
            lines = []
            for u, cat in lst:
                m = getattr(u, 'data', None)
                school = getattr(getattr(m, 'school', None), 'name', '') if m else ''
                grade = cat[2:].strip('() ')
                lines.append(f'- {display_name(u)} (mmo.mn ID {u.pk}, {cat[0]} ангилал: {grade}' +
                             (f', {school})' if school else ')'))
            warm = any((u.last_login and u.last_login >= ACTIVE_SINCE) or
                       (getattr(u, 'data', None) is not None and (u.data.wants_mathminds or
                        (u.data.last_activity and u.data.last_activity >= ACTIVE_SINCE))) for u, _c in lst)
            msgs.append({'email': e, 'ids': [u.pk for u, _c in lst], 'warm': warm, 'accounts': per_email.get(e, 0),
                         'who': 'сурагч' if len(lst) == 1 else f'{len(lst)} сурагч', 'students': '\n'.join(lines)})
        msgs.sort(key=lambda m: (not m['warm'], m['accounts'], m['email']))
        return msgs, stats

    def _shared_email(self, m, to, token_uid, subject=SUBJECT):
        site = settings.SITE_URL.rstrip('/')
        unsubscribe = f'{site}{reverse("round1_unsubscribe", args=[links.token_for_uid(token_uid)])}'
        body = SHARED_BODY.format(who=m['who'], students=m['students'], course=COURSE, package=PACKAGE,
                                  product=PRODUCT_URL, video=VIDEO_URL, unsubscribe=unsubscribe)
        return self._email(to, body, unsubscribe, subject), body

    def _handle_shared(self, opts):
        msgs, stats = self._shared_messages(opts)
        self.stdout.write(self.style.MIGRATE_HEADING(
            f'shared: {len(msgs)} хаяг, {sum(len(m["ids"]) for m in msgs)} сурагч '
            f'(1 сурагчтай {sum(len(m["ids"]) == 1 for m in msgs)}, идэвхтэй {sum(m["warm"] for m in msgs)}); '
            f'хассан: {dict(stats)}'))
        if opts['limit']:
            msgs = msgs[:opts['limit']]
        if opts['test_email']:
            own = links.accounts_for_email(opts['test_email']).first()
            if not own:
                raise CommandError(f'{opts["test_email"]} хаягтай идэвхтэй аккаунт алга.')
            samples = [next((m for m in msgs if len(m['ids']) == 1), None),
                       next((m for m in msgs if 2 <= len(m['ids']) <= 6), None)]
            for m in filter(None, samples):
                msg, _b = self._shared_email(m, opts['test_email'], own.pk, f'[ТЕСТ {len(m["ids"])}] {SUBJECT}')
                msg.send()
                self.stdout.write(self.style.SUCCESS(f'Тест ({m["email"]}, {len(m["ids"])} сурагч) → {opts["test_email"]}'))
            return
        if not opts['send']:
            for m in msgs[:opts['show']]:
                _msg, body = self._shared_email(m, m['email'], m['ids'][0])
                self.stdout.write('=' * 72 + f'\nTo: {m["email"]}\n' + '-' * 72 + f'\n{body}')
            self.stdout.write(self.style.WARNING('Юу ч илгээгээгүй.'))
            return
        if not opts['yes'] and input(f'{len(msgs)} имэйл илгээх үү? [yes/no]: ').strip().lower() != 'yes':
            return
        log_path = os.path.join(self._log_dir(), f'training_shared_{timezone.localtime():%Y%m%d_%H%M%S}.csv')
        connection = get_connection()
        interval = 1 / opts['rate'] if opts['rate'] > 0 else 0
        sent = failed = 0
        with open(log_path, 'w', newline='', encoding='utf-8') as f:
            log = csv.writer(f)
            log.writerow(['email', 'user_ids', 'status', 'message_id', 'error', 'time'])
            for i, m in enumerate(msgs, 1):
                msg, _b = self._shared_email(m, m['email'], m['ids'][0])
                msg.connection = connection
                ids = ' '.join(map(str, m['ids']))
                try:
                    msg.send()
                    status = getattr(msg, 'anymail_status', None)
                    log.writerow([m['email'], ids, 'sent', getattr(status, 'message_id', '') or '', '',
                                  timezone.now().isoformat()])
                    sent += 1
                except Exception as exc:
                    log.writerow([m['email'], ids, 'failed', '', str(exc)[:300], timezone.now().isoformat()])
                    failed += 1
                f.flush()
                if i % 100 == 0:
                    self.stdout.write(f'  {i}/{len(msgs)}...')
                time.sleep(interval)
        self.stdout.write(self.style.SUCCESS(f'Илгээсэн: {sent}, алдаа: {failed}. Лог: {log_path}'))
