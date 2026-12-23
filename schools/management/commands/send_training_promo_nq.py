"""
Олимпиадын бэлтгэл сургалтын 2-р ээлжийн зар — ММО-63 I даваанд C, D ангиллаар (Olympiad 279, 280) оролцсон
боловч II даваанд эрх АВААГҮЙ сурагчдын хаягт. Хаяг бүрт нэг имэйл (хуваалцсан хаягт сурагчдын тоогоор).
Илгээгч: baysa@mmo.mn. FB-д бэлдсэн «Хослол», «Тоо» постеруудыг HTML-д inline зураг болгон оруулна.

Хасна: II даваанд эрх авсан (Round2_Olympiad_*) аккаунттай хаяг, хар жагсаалт (bounce/complaint/SES),
unsubscribe, UserMeta.wants_mathminds=False, @mmo.mn, өмнөх бүх logs/training_*.csv-д «sent» болсон хаяг.

Сегмент (давалгааны дараалал):
  interested — wants_mathminds=True
  active     — 2025-09-01-ээс хойш нэвтэрсэн/идэвхтэй
  rest       — бусад

  python manage.py send_training_promo_nq                      # тоо + жишээ, юу ч илгээхгүй
  python manage.py send_training_promo_nq --test-email baysa.edu@gmail.com
  python manage.py send_training_promo_nq --segment interested --send
Постеруудыг --duo / --count-img-ээр сольж болно (тоо, хоног шинэчилсэн зураг).
"""
import csv
import glob
import os
import time
from collections import Counter, defaultdict
from datetime import datetime
from email.mime.image import MIMEImage

from django.conf import settings
from django.contrib.auth.models import User
from django.core.mail import EmailMultiAlternatives, get_connection
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count
from django.db.models.functions import Lower
from django.urls import reverse
from django.utils import timezone

from emails.html import text_to_html
from olympiad.models import Result
from schools import round1_links as links
from schools.campaign_blacklist import campaign_blocked_emails
from schools.management.commands.send_round1_info import display_name
from schools.moderator import norm_email

FROM_EMAIL = 'baysa@mmo.mn'
SUBJECT = 'IMO-гийн багийн ахлагчтай олимпиадын бэлтгэл — 5-р ангиас дээш'
ROUND1 = (279, 280)  # ММО-63 I даваа C, D
LOG_PREFIX = 'training_nq'
ACTIVE_SINCE = timezone.make_aware(datetime(2025, 9, 1))
SEGMENTS = ('interested', 'active', 'rest')
UTM = 'utm_source=mmo_email&utm_campaign=olymp_prep_nq'
PRODUCT_URL = f'https://mathminds.club/products/f5a2cd46-3699-4c29-9667-55b204f01eac?{UTM}'
VIDEO_URL = f'https://board.mathminds.club/?lesson=promo/week02&watch=1&{UTM}'
PROGRAM_PDF = os.path.expanduser('~/projects/olympiad-prep/hutulbur.pdf')
PROGRAM_NAME = 'MathMinds_olimpiadyn_beltgel_hutulbur.pdf'
IMG_DIR = os.path.expanduser('~/marketing/olymp-prep-promo/email_nq')
DUO_MARK, COUNT_MARK = '[[POSTER_DUO]]', '[[POSTER_COUNT]]'

BODY = """{greeting}

{intro}

Аймаг, дүүргийн олимпиадад энэ удаа эрх аваагүй ч олимпиадын системтэй бэлтгэлийг одооноос эхлүүлэх боломжтой. «Олимпиадын бэлтгэл · Анхан шат» онлайн сургалтыг IMO-д Монголын багийг ахалж байсан багш, IMO-гийн гурван удаагийн медальт сурагч хамтран хөтөлнө.

[[POSTER_DUO]]

- Б. Батбаясгалан багш: Олон улсын математикийн олимпиадад (IMO) Монголын багийг 2020, 2021, 2024 онд ахалсан. 2021 онд манай баг 11-р байр эзэлж, 2 алт, 2 мөнгө, 2 хүрэл медаль хүртсэн.
- С. Манлай, зочин сурагч: IMO-д 2024 онд хүрэл, 2025 онд мөнгө, 2026 онд хүрэл медаль хүртсэн. Улсын олимпиадын 2 удаагийн аварга.

Сургалтад юу байх вэ:
- Одооноос 1 дүгээр сарын 14 хүртэл: өмнөх жилүүдийн аймаг, дүүргийн олимпиадын бодлогын анализ.
- 2027 оноос хөтөлбөрийн дагуу 34 хичээл, 7 хоногт 2 хичээл: тооны онол, алгебр, геометр, комбинаторикийн үндэс, олимпиадын бодлого бодох арга.
- Долоо хоног бүр багштай онлайн уулзалт. Бичлэг нь үлддэг тул хүссэн үедээ нөхөж үзнэ.
- Бие даан бодох бодлого, даалгавар, тест. Самбарын хичээлийг хүссэн үедээ дахин үзэж болно.

[[POSTER_COUNT]]

2029 онд IMO Улаанбаатарт болно. Өнөөдрийн 5–8-р ангийн сурагчид 2029 онд эх орондоо IMO-д оролцох боломжтой үе. Тэр зам системтэй бэлтгэлээс эхэлдэг.

Төлбөр: 6 сарын гишүүнчлэл 50 000₮, нэг удаа төлнө (сар бүр биш). Төлбөр төлмөгц сургалтын клубт автоматаар элсэнэ.
Сургуулиараа хамт бүртгүүлбэл хөнгөлөлттэй: 5–9 сурагч бол нэг сурагчид 40 000₮, 10 ба түүнээс дээш бол 35 000₮. Сурагчдын жагсаалтыг (овог нэр, анги, mmo.mn ID) энэ имэйлд хариу болгон ирүүлнэ.
Математикийн багш нар ч хамрагдаж, сургалтын материалаар ангидаа хичээл зааж болно.

Хөтөлбөрийг хавсралт PDF-ээс үзнэ үү.

Танилцуулга видео (2 минут):
{video}

Бүртгүүлэх: mathminds.club-д mmo.mn-ийн бүртгэлээрээ нэвтэрч, эсвэл имэйлээрээ шинээр бүртгүүлнэ:
{product}

Асуулт байвал энэ имэйлд хариу бичээрэй.

Хүндэтгэсэн,
Б. Батбаясгалан

---
Та ММО-63-ын I давааны имэйлээр ямар мэдээлэл авахаа (ММО-гийн мэдээ, бусад олимпиад, MathMinds-ийн сургалт) сонгох боломжтой байсан. Сонголтоо энд харж, өөрчилж болно:
{interests}
Сурталчилгааны имэйл авахыг хүсэхгүй бол: {unsubscribe}
"""

SS_SUBJECT = 'Олимпиадын бэлтгэл онлайн сургалт — бага ангийн багш нарт'
SS_LOG_PREFIX = 'training_ss'
SS_UTM = 'utm_source=mmo_email&utm_campaign=olymp_prep_ss'
SS_BODY = """Сайн байна уу, {name} багш аа!

Математикийн олимпиадын бодлогын анхан шатны арга техниктэй танилцахыг хүсвэл «Олимпиадын бэлтгэл · Анхан шат» онлайн сургалтад хамрагдаж болно. Сургалтыг IMO-д Монголын багийг ахалж байсан багш, IMO-гийн гурван удаагийн медальт сурагч хамтран хөтөлнө.

[[POSTER_DUO]]

Сургалтад юу байх вэ:
- Одооноос 1 дүгээр сарын 14 хүртэл: өмнөх жилүүдийн аймаг, дүүргийн олимпиадын бодлогын анализ.
- 2027 оноос хөтөлбөрийн дагуу 34 хичээл, 7 хоногт 2 хичээл: тооны онол, алгебр, геометр, комбинаторикийн үндэс, олимпиадын бодлого бодох арга.
- Долоо хоног бүр багштай онлайн уулзалт. Бичлэг нь үлддэг тул хүссэн үедээ нөхөж үзнэ.
- Бие даан бодох бодлого, даалгавар, тест, самбарын хичээл.

Сурсан арга техникээ ангийнхаа математикт сонирхолтой сурагчидтай ажиллахдаа ашиглах боломжтой. Төлбөр: 6 сарын гишүүнчлэл 50 000₮, нэг удаа төлнө.

Сургалт үндсэндээ 5-р ангиас дээш сурагчдад зориулагдсан тул таны сурагчид ч дээд ангидаа хамрагдаж болно. Сургуулиараа хамт бүртгүүлбэл хөнгөлөлттэй: 5–9 сурагч бол нэг сурагчид 40 000₮, 10 ба түүнээс дээш бол 35 000₮.

[[POSTER_COUNT]]

2029 онд IMO Улаанбаатарт болно. Өнөөдрийн 5–8-р ангийн сурагчид 2029 онд эх орондоо IMO-д оролцох боломжтой үе. Тэр зам бага ангиас эхэлдэг.

Хөтөлбөрийг хавсралт PDF-ээс үзнэ үү.

Танилцуулга видео (2 минут):
{video}

Бүртгүүлэх: mathminds.club-д mmo.mn-ийн бүртгэлээрээ нэвтэрч, эсвэл имэйлээрээ шинээр бүртгүүлнэ:
{product}

Асуулт байвал энэ имэйлд хариу бичээрэй.

Хүндэтгэсэн,
Б. Батбаясгалан

---
Та ММО-63-ын I давааны имэйлээр ямар мэдээлэл авахаа (ММО-гийн мэдээ, бусад олимпиад, MathMinds-ийн сургалт) сонгох боломжтой байсан. Сонголтоо энд харж, өөрчилж болно:
{interests}
Сурталчилгааны имэйл авахыг хүсэхгүй бол: {unsubscribe}
"""


def _intro(students):
    if len(students) == 1:
        return 'ММО-63-ын I даваанд оролцсонд баярлалаа.'
    if len(students) <= 6:
        names = ', '.join(display_name(u) for u in students)
        return f'Энэ имэйл хаягаар бүртгэлтэй {names} нар ММО-63-ын I даваанд оролцсонд баярлалаа.'
    return (f'Энэ имэйл хаягаар бүртгэлтэй {len(students)} сурагч ММО-63-ын I даваанд оролцсонд баярлалаа. '
            'Сурагчдаа олимпиадад бэлтгэхэд энэ сургалт тустай гэж найдаж байна.')


class Command(BaseCommand):
    help = 'Олимпиадын бэлтгэл сургалтын зарыг I даваанд оролцсон, II даваанд эрх аваагүй C, D сурагчдын хаягт илгээнэ.'

    def add_arguments(self, parser):
        parser.add_argument('--segment', choices=SEGMENTS)
        parser.add_argument('--limit', type=int)
        parser.add_argument('--no-ses', action='store_true', help='SES suppression-ийг уншихгүй (зөвхөн dry-run-д)')
        parser.add_argument('--test-email', help='Ганц болон олон сурагчтай хаягийн жишээг [ТЕСТ] гарчигтай илгээнэ')
        parser.add_argument('--send', action='store_true')
        parser.add_argument('--yes', action='store_true')
        parser.add_argument('--rate', type=float, default=5)
        parser.add_argument('--show', type=int, default=1)
        parser.add_argument('--duo', default=os.path.join(IMG_DIR, 'duo.jpg'))
        parser.add_argument('--primary-teachers', action='store_true', help='Бага ангийн багш нарт (level S)')
        parser.add_argument('--count-img', default=os.path.join(IMG_DIR, 'count.jpg'))

    def _log_dir(self):
        return os.path.join(settings.BASE_DIR, 'logs')

    def _audience(self, opts):
        from emails.models import EmailUnsubscribe
        excluded = campaign_blocked_emails(with_ses=not opts['no_ses'])
        excluded |= {norm_email(e) for e in EmailUnsubscribe.objects.values_list('email', flat=True)}
        for path in glob.glob(os.path.join(self._log_dir(), 'training_*.csv')):
            with open(path, newline='', encoding='utf-8-sig') as f:
                excluded |= {norm_email(r['email']) for r in csv.DictReader(f) if r.get('status') == 'sent'}
        r2 = set(User.objects.filter(groups__name__startswith='Round2_Olympiad_').values_list('id', flat=True))
        r2_emails = {norm_email(e) for e in User.objects.filter(id__in=r2).values_list('email', flat=True) if e}
        part = set(Result.objects.filter(olympiad_id__in=ROUND1).values_list('contestant_id', flat=True)) - r2
        stats = Counter()
        by_email = defaultdict(list)
        for u in User.objects.filter(id__in=part, is_active=True).select_related('data').order_by('id'):
            e = norm_email(u.email or '')
            m = getattr(u, 'data', None)
            if not e or '@' not in e or e.endswith('@mmo.mn'):
                stats['no_email'] += 1
            elif m is not None and m.wants_mathminds is False:
                stats['opted_out'] += 1
            elif e in excluded:
                stats['excluded'] += 1
            elif e in r2_emails:
                stats['address_has_qualified'] += 1
            else:
                by_email[e].append(u)
        rows = []
        for e, studs in by_email.items():
            if any(getattr(u, 'data', None) is not None and u.data.wants_mathminds for u in studs):
                seg = 'interested'
            elif any((u.last_login and u.last_login >= ACTIVE_SINCE) or
                     (getattr(u, 'data', None) is not None and u.data.last_activity and
                      u.data.last_activity >= ACTIVE_SINCE) for u in studs):
                seg = 'active'
            else:
                seg = 'rest'
            rows.append((seg, e, studs))
        rows.sort(key=lambda r: (SEGMENTS.index(r[0]), r[1]))
        return rows, stats

    def _audience_ss(self, opts):
        from emails.models import EmailUnsubscribe
        excluded = campaign_blocked_emails(with_ses=not opts['no_ses'])
        excluded |= {norm_email(e) for e in EmailUnsubscribe.objects.values_list('email', flat=True)}
        for path in glob.glob(os.path.join(self._log_dir(), 'training_*.csv')):
            with open(path, newline='', encoding='utf-8-sig') as f:
                excluded |= {norm_email(r['email']) for r in csv.DictReader(f) if r.get('status') == 'sent'}
        stats = Counter()
        by_email = {}
        for u in (User.objects.filter(is_active=True, data__level__name__startswith='S')
                  .select_related('data').order_by('id')):
            e = norm_email(u.email or '')
            m = u.data
            if not e or '@' not in e or e.endswith('@mmo.mn'):
                stats['no_email'] += 1
            elif m.wants_mathminds is False:
                stats['opted_out'] += 1
            elif e in excluded:
                stats['excluded'] += 1
            else:
                by_email.setdefault(e, [u])
        rows = []
        for e, studs in by_email.items():
            u = studs[0]
            if u.data.wants_mathminds:
                seg = 'interested'
            elif (u.last_login and u.last_login >= ACTIVE_SINCE) or (u.data.last_activity and u.data.last_activity >= ACTIVE_SINCE):
                seg = 'active'
            else:
                seg = 'rest'
            rows.append((seg, e, studs))
        rows.sort(key=lambda r: (SEGMENTS.index(r[0]), r[1]))
        return rows, stats

    def _message(self, to, studs, token_uid, opts, subject=SUBJECT):
        site = settings.SITE_URL.rstrip('/')
        token = links.token_for_uid(token_uid)
        unsubscribe = f'{site}{reverse("round1_unsubscribe", args=[token])}'
        interests = f'{site}{reverse("round1_info", args=[token])}'
        if opts.get('primary_teachers'):
            body = SS_BODY.format(name=display_name(studs[0]), video=VIDEO_URL.replace(UTM, SS_UTM),
                                  product=PRODUCT_URL.replace(UTM, SS_UTM), interests=interests, unsubscribe=unsubscribe)
        else:
            greeting = f'Сайн байна уу, {display_name(studs[0])}!' if len(studs) == 1 else 'Сайн байна уу?'
            body = BODY.format(greeting=greeting, intro=_intro(studs), video=VIDEO_URL, product=PRODUCT_URL,
                               interests=interests, unsubscribe=unsubscribe)
        text = body.replace(DUO_MARK + '\n\n', '').replace(COUNT_MARK + '\n\n', '')
        html = text_to_html(body)
        img = '<p><img src="cid:{cid}" alt="{alt}" width="540" style="max-width:100%;height:auto;border:0"></p>'
        for mark, cid, alt in ((DUO_MARK, 'duo', 'Б. Батбаясгалан, С. Манлай'), (COUNT_MARK, 'count', 'Сургалтад нэгдсэн сурагчид')):
            html = html.replace(f'<p>{mark}</p>', img.format(cid=cid, alt=alt)).replace(mark, img.format(cid=cid, alt=alt))
        msg = EmailMultiAlternatives(
            subject=subject, body=text, from_email=f'Б. Батбаясгалан <{FROM_EMAIL}>', to=[to], reply_to=[FROM_EMAIL],
            headers={'List-Unsubscribe': f'<{unsubscribe}>', 'List-Unsubscribe-Post': 'List-Unsubscribe=One-Click'})
        msg.attach_alternative(html, 'text/html')
        msg.mixed_subtype = 'related'
        for cid, path in (('duo', opts['duo']), ('count', opts['count_img'])):
            with open(path, 'rb') as f:
                part = MIMEImage(f.read())
            part.add_header('Content-ID', f'<{cid}>')
            part.add_header('Content-Disposition', 'inline', filename=os.path.basename(path))
            msg.attach(part)
        with open(PROGRAM_PDF, 'rb') as f:
            msg.attach(PROGRAM_NAME, f.read(), 'application/pdf')
        return msg, text

    def handle(self, *args, **opts):
        for p in (opts['duo'], opts['count_img'], PROGRAM_PDF):
            if not os.path.exists(p):
                raise CommandError(f'Файл алга: {p}')
        ss = opts['primary_teachers']
        subject = SS_SUBJECT if ss else SUBJECT
        rows, stats = self._audience_ss(opts) if ss else self._audience(opts)
        seg = Counter(r[0] for r in rows)
        sizes = Counter('1' if len(r[2]) == 1 else '2–6' if len(r[2]) <= 6 else '7+' for r in rows)
        self.stdout.write(self.style.MIGRATE_HEADING(
            f'{subject} | илгээгч: {FROM_EMAIL}\n'
            f'  Илгээж болох: {len(rows)} хаяг / {sum(len(r[2]) for r in rows)} сурагч '
            f'({", ".join(f"{s} {seg[s]}" for s in SEGMENTS)}); хаягийн хэмжээ {dict(sizes)}\n'
            f'  Хассан: {dict(stats)}'))
        if opts['test_email']:
            own = links.accounts_for_email(opts['test_email']).first()
            if not own:
                raise CommandError(f'{opts["test_email"]} хаягтай идэвхтэй аккаунт алга.')
            samples = ([rows[0]] if ss and rows else
                       [next((r for r in rows if len(r[2]) == 1), None),
                        next((r for r in rows if 2 <= len(r[2]) <= 6), None),
                        next((r for r in rows if len(r[2]) > 6), None)])
            for r in filter(None, samples):
                msg, _t = self._message(opts['test_email'], r[2], own.pk, opts, f'[ТЕСТ {len(r[2])}] {subject}')
                msg.send()
                self.stdout.write(self.style.SUCCESS(f'Тест ({len(r[2])} сурагч, {r[0]}) → {opts["test_email"]}. Лог бичигдээгүй.'))
            return
        if opts['segment']:
            rows = [r for r in rows if r[0] == opts['segment']]
        if opts['limit']:
            rows = rows[:opts['limit']]
        self.stdout.write(f'  Энэ удаа: {len(rows)}')
        if not opts['send']:
            for s, e, studs in rows[:opts['show']]:
                _m, text = self._message(e, studs, studs[0].pk, opts, subject)
                self.stdout.write('=' * 72 + f'\nTo: {e} [{s}, {len(studs)}]\nSubject: {subject}\n' + '-' * 72 + f'\n{text}')
            self.stdout.write(self.style.WARNING('Юу ч илгээгээгүй. --test-email эсвэл --send ашиглана уу.'))
            return
        if not rows:
            self.stdout.write('Илгээх имэйл алга.')
            return
        if not opts['yes'] and input(f'{len(rows)} имэйл илгээх үү? [yes/no]: ').strip().lower() != 'yes':
            self.stdout.write('Цуцаллаа.')
            return
        log_path = os.path.join(self._log_dir(), f'{SS_LOG_PREFIX if ss else LOG_PREFIX}_{timezone.localtime():%Y%m%d_%H%M%S}.csv')
        connection = get_connection()
        interval = 1 / opts['rate'] if opts['rate'] > 0 else 0
        sent = failed = 0
        with open(log_path, 'w', newline='', encoding='utf-8') as f:
            log = csv.writer(f)
            log.writerow(['email', 'user_ids', 'segment', 'status', 'message_id', 'error', 'time'])
            for i, (s, e, studs) in enumerate(rows, 1):
                msg, _t = self._message(e, studs, studs[0].pk, opts, subject)
                msg.connection = connection
                ids = ' '.join(str(u.pk) for u in studs)
                try:
                    msg.send()
                    status = getattr(msg, 'anymail_status', None)
                    log.writerow([e, ids, s, 'sent', getattr(status, 'message_id', '') or '', '', timezone.now().isoformat()])
                    sent += 1
                except Exception as exc:
                    log.writerow([e, ids, s, 'failed', '', str(exc)[:300], timezone.now().isoformat()])
                    failed += 1
                f.flush()
                if i % 100 == 0:
                    self.stdout.write(f'  {i}/{len(rows)}...')
                time.sleep(interval)
        self.stdout.write(self.style.SUCCESS(f'Илгээсэн: {sent}, алдаа: {failed}. Лог: {log_path}'))
