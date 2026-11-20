"""
Системийн түр бүртгэлийг бодит хэрэглэгчтэй тааруулж CSV гаргана (mmo-system-accounts, 7 хоног 2).
ЗӨВХӨН DRY-RUN: санд юу ч бичихгүй, нэгтгэхгүй.

  python manage.py match_placeholders                          # бүгд → match_placeholders_YYYYMMDD.csv
  python manage.py match_placeholders --out /tmp/m.csv --source mmo60
  python manage.py match_placeholders --sample-b 100 --seed 1  # + B-ийн 100 санамсаргүй хос (гар шалгалтад)
  python manage.py match_placeholders --sample-b 70 --sample-exclude old_B_sample.csv  # нэмэлт түүвэр

Ангиллын тодорхойлолт: accounts/placeholder_matching.py.
"""
import csv
import random
from collections import Counter, defaultdict
from datetime import date

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from accounts.models import UserMeta
from accounts.placeholder_matching import SCHOOL_GRADES, Matcher, Person, norm_name, norm_reg
from accounts.placeholders import with_olympiad_data_q
from olympiad.models import Award, Result, ScoreSheet

CATEGORIES = 'ABCD'
COLUMNS = [
    'category', 'reason', 'grade_check', 'conflict_olympiads', 'n_candidates', 'candidate_ids',
    'ph_id', 'ph_username', 'ph_source', 'ph_first', 'ph_last', 'ph_school_id', 'ph_reg_num',
    'ph_grade_now', 'ph_results', 'ph_awards', 'ph_scoresheets',
    'real_id', 'real_username', 'real_first', 'real_last', 'real_school_id', 'real_reg_num',
    'real_grade_now', 'real_profile_grade', 'real_last_login',
]
SAMPLE_COLUMNS = COLUMNS + ['зөв_эсэх (1/0)', 'тайлбар']


def school_year_start(d):
    """Хичээлийн жил 8-р сарын 1-нээс эхэлнэ (SchoolYear хүснэгттэй ижил)."""
    return d.year if d.month >= 8 else d.year - 1


class Command(BaseCommand):
    help = 'Placeholder бүртгэлийг бодит хэрэглэгчтэй тааруулж A/B/C/D CSV гаргана (dry-run, санд бичихгүй)'

    def add_arguments(self, parser):
        parser.add_argument('--out', help='CSV зам (анхдагч: ./match_placeholders_YYYYMMDD.csv)')
        parser.add_argument('--source', choices=[c for c, _ in UserMeta.PlaceholderSource.choices],
                            help='Зөвхөн нэг эх')
        parser.add_argument('--include-empty', action='store_true',
                            help='Олимпиадын өгөгдөлгүй placeholder-ийг ч оруулах')
        parser.add_argument('--sample-b', type=int, default=0, metavar='N',
                            help='B ангиллаас N санамсаргүй хосыг тусдаа CSV-д гаргах (#185 гар шалгалт)')
        parser.add_argument('--seed', type=int, default=None, help='Санамсаргүй түүврийн seed')
        parser.add_argument('--sample-exclude', action='append', default=[], metavar='CSV',
                            help='Өмнө шалгасан түүвэр (ph_id баганатай CSV) — эдгээрийг шинэ түүврээс хасна; '
                                 'олон удаа өгч болно')

    def handle(self, *args, **opts):
        today = timezone.localdate()
        current_year = school_year_start(today)
        out = opts['out'] or f'match_placeholders_{today:%Y%m%d}.csv'

        ph_qs = User.objects.filter(data__is_placeholder=True)
        if opts['source']:
            ph_qs = ph_qs.filter(data__placeholder_source=opts['source'])
        skipped_empty = 0
        if not opts['include_empty']:
            skipped_empty = ph_qs.exclude(with_olympiad_data_q()).count()
            ph_qs = ph_qs.filter(with_olympiad_data_q())
        real_qs = User.objects.filter(is_active=True, is_superuser=False, data__isnull=False,
                                      data__is_placeholder=False)

        self.stdout.write('Өгөгдөл уншиж байна...')
        placeholders = self._load(ph_qs, current_year, placeholder=True)
        reals = self._load(real_qs, current_year, placeholder=False)
        self.stdout.write(f'  placeholder {len(placeholders)} (өгөгдөлгүй алгассан {skipped_empty}) · '
                          f'бодит хэрэглэгч {len(reals)} · хичээлийн жил {current_year}-{current_year + 1}')

        matcher = Matcher(reals.values(), current_year)
        matches = [matcher.classify(p) for p in placeholders.values()]

        # Нэг бодит хэрэглэгч олон A/B-д таарвал аль нь ч автоматаар биш — C руу
        claimed = Counter(m.real.id for m in matches if m.category in 'AB')
        for m in matches:
            if m.category in 'AB' and claimed[m.real.id] > 1:
                m.category, m.reason = 'C', f'{m.reason}+бодит_давхар({claimed[m.real.id]})'

        rows = [self._row(m, current_year) for m in matches]
        rows.sort(key=lambda r: (r['category'], r['ph_source'], r['ph_id']))
        self._write(out, COLUMNS, rows)

        self._summary(matches)
        self.stdout.write(self.style.SUCCESS(f'\nCSV: {out}  ({len(rows)} мөр). Санд өөрчлөлт ороогүй.'))

        if opts['sample_b']:
            b_rows = [r for r in rows if r['category'] == 'B']
            if opts['sample_exclude']:
                checked = self._read_ph_ids(opts['sample_exclude'])
                before = len(b_rows)
                b_rows = [r for r in b_rows if r['ph_id'] not in checked]
                self.stdout.write(f'B-ийн {before - len(b_rows)} мөрийг өмнө шалгасан тул түүврээс хаслаа.')
            n = min(opts['sample_b'], len(b_rows))
            if n < opts['sample_b']:
                self.stdout.write(self.style.WARNING(f'B ангилалд ердөө {len(b_rows)} мөр байна.'))
            sample = random.Random(opts['seed']).sample(b_rows, n)
            sample_out = out[:-4] + '_B_sample.csv' if out.endswith('.csv') else out + '_B_sample.csv'
            self._write(sample_out, SAMPLE_COLUMNS, sample)
            self.stdout.write(self.style.SUCCESS(
                f'B түүвэр: {sample_out}  ({n} хос). «зөв_эсэх» баганыг бөглөж алдааны хувийг тооцно '
                f'(шалгуур < 2%).'))

    # --- унших ---------------------------------------------------------------

    def _load(self, users_qs, current_year, placeholder):
        people = {}
        fields = ('id', 'username', 'first_name', 'last_name', 'last_login', 'date_joined',
                  'data__school_id', 'data__province_id', 'data__reg_num', 'data__grade_id',
                  'data__placeholder_source')
        for (uid, uname, fn, ln, last_login, joined, school, prov, reg, grade, src) in \
                users_qs.values_list(*fields).iterator(chunk_size=5000):
            p = Person(id=uid, username=uname, first=norm_name(fn), last=norm_name(ln),
                       raw_first=fn or '', raw_last=ln or '', school_id=school, province_id=prov,
                       reg=norm_reg(reg), raw_reg=reg or '', profile_grade=grade, source=src or '',
                       last_login=last_login)
            # Профайлын анги: бодит хэрэглэгч сүүлд нэвтэрсэн (эсвэл бүртгүүлсэн) жилийнх гэж үзнэ.
            # Placeholder-ийн профайлын анги найдваргүй (auto-user бүгд «Дэмжигч») тул зөвхөн дүнгээс.
            if not placeholder and grade in SCHOOL_GRADES:
                seen = timezone.localtime(last_login or joined).date() if (last_login or joined) else date.today()
                p.grade_obs.append((grade, school_year_start(seen)))
            people[uid] = p

        ids = users_qs.values('id')
        # Дүнгийн үеийн анги + хичээлийн жил
        for uid, g, sy_start in (Result.objects.filter(contestant__in=ids, user_grade__in=list(SCHOOL_GRADES))
                                 .values_list('contestant_id', 'user_grade', 'olympiad__school_year__start')
                                 .distinct().iterator(chunk_size=20000)):
            if sy_start and uid in people:
                people[uid].grade_obs.append((g, sy_start.year))
        for uid, g, sy_start in (Award.objects.filter(contestant__in=ids, grade_id__in=list(SCHOOL_GRADES))
                                 .values_list('contestant_id', 'grade_id', 'olympiad__school_year__start')
                                 .distinct().iterator(chunk_size=20000)):
            if sy_start and uid in people:
                people[uid].grade_obs.append((g, sy_start.year))

        # Олимпиадын олонлог (зөрчил) ба тоо
        counts = defaultdict(Counter)
        for model, user_field, key in ((Result, 'contestant_id', 'n_results'),
                                       (Award, 'contestant_id', 'n_awards'),
                                       (ScoreSheet, 'user_id', 'n_sheets')):
            flt = {user_field.replace('_id', '') + '__in': ids}
            for uid, oly in model.objects.filter(**flt).values_list(user_field, 'olympiad_id').iterator(chunk_size=50000):
                if uid in people:
                    counts[uid][key] += 1
                    if oly:
                        people[uid].olympiads.add(oly)
        if placeholder:
            for uid, c in counts.items():
                p = people[uid]
                p.n_results, p.n_awards, p.n_sheets = c['n_results'], c['n_awards'], c['n_sheets']
        return people

    # --- гаргах --------------------------------------------------------------

    def _row(self, m, current_year):
        ph, r = m.placeholder, m.real
        row = {
            'category': m.category, 'reason': m.reason, 'grade_check': m.grade,
            'conflict_olympiads': ';'.join(map(str, m.conflict_olympiads)),
            'n_candidates': len(m.candidates), 'candidate_ids': ';'.join(str(c.id) for c in m.candidates[:20]),
            'ph_id': ph.id, 'ph_username': ph.username, 'ph_source': ph.source,
            'ph_first': ph.raw_first, 'ph_last': ph.raw_last, 'ph_school_id': ph.school_id or '',
            'ph_reg_num': ph.raw_reg, 'ph_grade_now': _g(ph.grade_now(current_year)),
            'ph_results': ph.n_results, 'ph_awards': ph.n_awards, 'ph_scoresheets': ph.n_sheets,
        }
        if r:
            row.update({
                'real_id': r.id, 'real_username': r.username, 'real_first': r.raw_first,
                'real_last': r.raw_last, 'real_school_id': r.school_id or '', 'real_reg_num': r.raw_reg,
                'real_grade_now': _g(r.grade_now(current_year)), 'real_profile_grade': r.profile_grade or '',
                'real_last_login': r.last_login.isoformat(timespec='minutes') if r.last_login else '',
            })
        return row

    def _read_ph_ids(self, paths):
        ids = set()
        for path in paths:
            try:
                with open(path, encoding='utf-8-sig', newline='') as f:
                    ids.update(int(r['ph_id']) for r in csv.DictReader(f) if (r.get('ph_id') or '').strip())
            except (OSError, KeyError, ValueError) as e:
                raise CommandError(f'{path}: ph_id уншиж чадсангүй ({e})')
        return ids

    def _write(self, path, columns, rows):
        try:
            with open(path, 'w', newline='', encoding='utf-8-sig') as f:   # Excel-д кирилл зөв харагдана
                w = csv.DictWriter(f, fieldnames=columns, extrasaction='ignore')
                w.writeheader()
                w.writerows(rows)
        except OSError as e:
            raise CommandError(f'{path}: {e}')

    def _summary(self, matches):
        by_src = defaultdict(Counter)
        reasons = defaultdict(Counter)
        for m in matches:
            by_src[m.placeholder.source][m.category] += 1
            reasons[m.category][m.reason] += 1
        self.stdout.write('\n{:<10} {:>7} {:>7} {:>7} {:>7} {:>7}'.format('эх', *CATEGORIES, 'нийт'))
        total = Counter()
        for src in sorted(by_src):
            c = by_src[src]
            total.update(c)
            self.stdout.write('{:<10} {:>7} {:>7} {:>7} {:>7} {:>7}'.format(
                src, *(c[k] for k in CATEGORIES), sum(c.values())))
        self.stdout.write('{:<10} {:>7} {:>7} {:>7} {:>7} {:>7}'.format(
            'НИЙТ', *(total[k] for k in CATEGORIES), sum(total.values())))
        for cat in CATEGORIES:
            if reasons[cat]:
                self.stdout.write(f'\n{cat}: ' + ', '.join(f'{k} {v}' for k, v in reasons[cat].most_common()))


def _g(v):
    return '' if v is None else v
