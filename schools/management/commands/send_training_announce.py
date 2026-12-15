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

--provinces: аймаг/дүүргийн мэргэжилтнүүдэд (province_admins: contact_person, registrar, Province_X_Managers)
аймаг тус бүрийн C, D-д эрх авсан сурагчдын тоотой нэг богино зар, «сургуулиудаа түгээнэ үү» хүсэлттэй.
Лог: logs/training_province_*.csv.
  python manage.py send_training_announce --provinces [--test-email ...|--send]
"""
import csv
import glob
import os
import time
from collections import Counter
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
from schools.moderator import blocked_emails, norm_email, province_admins

FROM_EMAIL = 'baysa@mmo.mn'
SUBJECT = 'Аймаг, дүүргийн олимпиадад бэлтгэх сургалт'
LOG_GLOB = 'training_announce_*.csv'
GROUPS = {'Round2_Olympiad_287': 'C (5–6-р анги)', 'Round2_Olympiad_288': 'D (7–8-р анги)'}
ACTIVE_SINCE = timezone.make_aware(datetime(2026, 9, 1))
SEGMENTS = ('interested', 'active', 'rest')
UTM = 'utm_source=mmo_email&utm_campaign=olymp_prep'
PRODUCT_URL = f'https://mathminds.club/products/f5a2cd46-3699-4c29-9667-55b204f01eac?{UTM}'
VIDEO_URL = f'https://board.mathminds.club/?lesson=promo/week02&watch=1&{UTM}'

BODY = """Сайн байна уу, {name}!

Та ММО-63-ын II даваанд (аймаг, дүүргийн олимпиад, 2027 оны 1 дүгээр сарын 14) {category} ангилалд эрх авсанд баяр хүргэе.

Аймаг, дүүргийн олимпиадад шалгарсан сурагчдад зориулсан «Олимпиадын бэлтгэл» онлайн сургалт эхэлж байна:

- 1 дүгээр сарын 14 хүртэл өмнөх жилүүдийн II давааны бодлогын анализ.
- Түүнээс цааш хөтөлбөрийн дагуу 34 хичээл, 7 хоногт 2 хичээл: тооны онол, алгебр, геометр, комбинаторикийн үндэс, олимпиадын бодлого бодох арга.
- Бие даан бодох бодлого, гэрийн даалгавар, шалгах тест. Самбарын хичээлийг хүссэн үедээ дахин үзэж болно.
- 7 хоног бүр багштай онлайн уулзалт (бичлэгийг хадгална).
- Багш: Б. Батбаясгалан (Математикийн олимпиадын хороо), С. Манлай (2026 оны улсын аварга, ОУМО-ын мөнгө, хүрэл медальтан).

Гишүүнчлэл: 6 сар, 50 000₮. Төлбөр төлмөгц сургалтын клубт автоматаар элсэнэ.

Танилцуулга видео (2 минут):
{video}

Бүртгүүлэх (mmo.mn-ийн бүртгэлээрээ нэвтэрч болно):
{product}

Асуулт байвал энэ имэйлд хариу бичээрэй.

Хүндэтгэсэн,
Б. Батбаясгалан

---
Ийм мэдээлэл авахыг хүсэхгүй бол: {unsubscribe}
"""


PROVINCE_LOG_GLOB = 'training_province_*.csv'
PROVINCE_SUBJECT = 'Аймаг, дүүргийн олимпиадад бэлтгэх сургалт — {province}'
PROVINCE_BODY = """Сайн байна уу?

ММО-63-ын II даваанд (2027 оны 1 дүгээр сарын 14) эрх авсан сурагчид — {province}: C ангилалд {c}, D ангилалд {d}.

Эдгээр сурагчдад зориулж «Олимпиадын бэлтгэл» онлайн сургалт эхэлж байна:
- 1 дүгээр сарын 14 хүртэл өмнөх жилүүдийн II давааны бодлогын анализ.
- Түүнээс цааш хөтөлбөрийн дагуу 34 хичээл, 7 хоногт 2 хичээл.
- 7 хоног бүр багштай онлайн уулзалт.
- Багш: Б. Батбаясгалан (Математикийн олимпиадын хороо), С. Манлай (2026 оны улсын аварга, ОУМО-ын мөнгө, хүрэл медальтан).
- Гишүүнчлэл: 6 сар, 50 000₮.

Танилцуулга видео (2 минут):
{video}

Бүртгүүлэх:
{product}

Энэ мэдээллийг харьяа сургуулиуд, математикийн багш нартаа түгээж өгвөл бид их баярлах болно.

Хүндэтгэсэн,
Б. Батбаясгалан
"""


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
        return msg

    # ---------------------------------------------------------------- output

    def handle(self, *args, **opts):
        if opts['provinces']:
            return self._handle_provinces(opts)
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

    # ------------------------------------------------------------ provinces

    def _province_messages(self):
        counts = Counter()
        for gname, cat in GROUPS.items():
            for pid in User.objects.filter(groups__name=gname, is_active=True).values_list('data__province_id', flat=True):
                if pid:
                    counts[(pid, cat[0])] += 1
        sent = set()
        for path in glob.glob(os.path.join(self._log_dir(), PROVINCE_LOG_GLOB)):
            with open(path, newline='', encoding='utf-8-sig') as f:
                sent |= {(norm_email(r['email']), r['province_id']) for r in csv.DictReader(f) if r['status'] == 'sent'}
        blocked = blocked_emails() | campaign_blocked_emails()
        out = []
        for p in Province.objects.order_by('id'):
            c, d = counts[(p.id, 'C')], counts[(p.id, 'D')]
            if not (c or d):
                continue
            for u in sorted(province_admins(p, blocked), key=lambda u: u.pk):
                e = norm_email(u.email)
                if (e, str(p.id)) in sent:
                    continue
                body = PROVINCE_BODY.format(name=display_name(u), province=p.name, c=c, d=d,
                                            video=VIDEO_URL, product=PRODUCT_URL)
                out.append({'email': e, 'province_id': p.id, 'subject': PROVINCE_SUBJECT.format(province=p.name),
                            'body': body})
        # нэг хаяг нэг аймагт нэг л удаа
        uniq = {}
        for m in out:
            uniq.setdefault((m['email'], m['province_id']), m)
        return list(uniq.values())

    def _province_email(self, m, to, subject=None):
        msg = EmailMultiAlternatives(subject=subject or m['subject'], body=m['body'],
                                     from_email=f'Б. Батбаясгалан <{FROM_EMAIL}>', to=[to], reply_to=[FROM_EMAIL])
        msg.attach_alternative(text_to_html(m['body']), 'text/html')
        return msg

    def _handle_provinces(self, opts):
        msgs = self._province_messages()
        self.stdout.write(self.style.MIGRATE_HEADING(
            f'Мэргэжилтнүүдэд: {len(msgs)} имэйл, {len({m["email"] for m in msgs})} хаяг, '
            f'{len({m["province_id"] for m in msgs})} аймаг/дүүрэг'))
        if opts['test_email']:
            if msgs:
                self._province_email(msgs[0], opts['test_email'], '[ТЕСТ] ' + msgs[0]['subject']).send()
                self.stdout.write(self.style.SUCCESS(f'Тест → {opts["test_email"]}. Лог бичигдээгүй.'))
            return
        if not opts['send']:
            for m in msgs[:opts['show']]:
                self.stdout.write('=' * 72 + f'\nTo: {m["email"]}\nSubject: {m["subject"]}\n' + '-' * 72 + f'\n{m["body"]}')
            self.stdout.write(self.style.WARNING('Юу ч илгээгээгүй.'))
            return
        if not opts['yes'] and input(f'{len(msgs)} имэйл илгээх үү? [yes/no]: ').strip().lower() != 'yes':
            return
        log_path = os.path.join(self._log_dir(), f'training_province_{timezone.localtime():%Y%m%d_%H%M%S}.csv')
        connection = get_connection()
        sent = failed = 0
        with open(log_path, 'w', newline='', encoding='utf-8') as f:
            log = csv.writer(f)
            log.writerow(['email', 'province_id', 'status', 'message_id', 'error', 'time'])
            for m in msgs:
                msg = self._province_email(m, m['email'])
                msg.connection = connection
                try:
                    msg.send()
                    status = getattr(msg, 'anymail_status', None)
                    log.writerow([m['email'], m['province_id'], 'sent', getattr(status, 'message_id', '') or '', '',
                                  timezone.now().isoformat()])
                    sent += 1
                except Exception as exc:
                    log.writerow([m['email'], m['province_id'], 'failed', '', str(exc)[:300], timezone.now().isoformat()])
                    failed += 1
                f.flush()
                time.sleep(0.3)
        self.stdout.write(self.style.SUCCESS(f'Илгээсэн: {sent}, алдаа: {failed}. Лог: {log_path}'))
