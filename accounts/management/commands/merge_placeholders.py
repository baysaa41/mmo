"""
A+B ангиллын системийн түр бүртгэлийн дүнг бодит хэрэглэгч рүү шилжүүлнэ (mmo-system-accounts, 7 хоног 3).

  python manage.py merge_placeholders --csv M.csv --list-batches            # хичээлийн жилээр хэдэн хос
  python manage.py merge_placeholders --csv M.csv --school-year 60          # dry-run
  python manage.py merge_placeholders --csv M.csv --school-year 60 --limit 20 --apply
  python manage.py merge_placeholders --rollback 20261121-101500-sy60      # багцыг буцаах (--apply-тай)

M.csv = match_placeholders-ийн гаралт. Зарчим (ТӨЛӨВЛӨГӨӨ §2):
  · Устгахгүй — placeholder идэвхгүй болно, UserMeta.is_placeholder хэвээр.
  · Зөвхөн Result/Award/ScoreSheet-ийн хэрэглэгчийг солино; ID бүрийг PlaceholderMerge-д бичнэ.
  · Бодит хэрэглэгчийн профайл, бүлэг, и-мэйлд хүрэхгүй. И-мэйл илгээхгүй.
  · Хэрэгжүүлэх үед дахин шалгана (зөрчил, идэвхтэй эсэх, өмнө нэгтгэсэн эсэх); тоо таарахгүй бол бүх багц буцна.
"""
import csv
from collections import Counter, defaultdict
from io import StringIO

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import PlaceholderMerge
from olympiad.models import Award, Olympiad, Result, SchoolYear, ScoreSheet

MOVED_MODELS = ((Result, 'contestant'), (Award, 'contestant'), (ScoreSheet, 'user'))


def _olympiads(user_ids):
    out = defaultdict(set)
    for model, f in MOVED_MODELS:
        for uid, oly in model.objects.filter(**{f'{f}_id__in': user_ids}).values_list(f'{f}_id', 'olympiad_id').distinct():
            if oly:
                out[uid].add(oly)
    return out


def _counts(user_ids):
    out = defaultdict(Counter)
    for model, f in MOVED_MODELS:
        for uid in model.objects.filter(**{f'{f}_id__in': user_ids}).values_list(f'{f}_id', flat=True).iterator():
            out[uid][model.__name__] += 1
    return out


def _totals():
    return {m.__name__: m.objects.count() for m, _ in MOVED_MODELS}


def clear_caches(olympiad_ids):
    """generate_scoresheets-ийн кэш цэвэрлэгээг дахин ашиглана (статистик, квот, оноон хүснэгт)."""
    from olympiad.management.commands.generate_scoresheets import Command as GenerateScoresheets
    cmd = GenerateScoresheets(stdout=StringIO(), stderr=StringIO())
    for oid in sorted(olympiad_ids):
        cmd.clear_olympiad_cache(oid)


class Command(BaseCommand):
    help = 'A+B placeholder-ийн дүнг бодит хэрэглэгч рүү багцаар шилжүүлнэ (анхдагч нь dry-run)'

    def add_arguments(self, parser):
        parser.add_argument('--csv', help='match_placeholders-ийн CSV')
        parser.add_argument('--categories', default='AB', help='Нэгтгэх ангилал (анхдагч AB)')
        parser.add_argument('--school-year', type=int, help='Placeholder-ийн хамгийн сүүлийн дүнгийн SchoolYear.id')
        parser.add_argument('--limit', type=int, help='Багцын дээд хэмжээ')
        parser.add_argument('--list-batches', action='store_true', help='Хичээлийн жилээр бэлэн хосын тоо')
        parser.add_argument('--rollback', metavar='BATCH', help='Багцыг буцаах')
        parser.add_argument('--apply', action='store_true', help='Хэрэгжүүлэх (өгөхгүй бол dry-run)')

    def handle(self, *args, **o):
        if o['rollback']:
            return self.rollback(o['rollback'], o['apply'])
        if not o['csv']:
            raise CommandError('--csv заавал')
        pairs, skipped = self.prepare(o['csv'], set(o['categories'].upper()))

        if o['list_batches'] or o['school_year'] is None:
            by_sy = Counter(p['sy'] for p in pairs)
            names = dict(SchoolYear.objects.values_list('id', 'name'))
            self.stdout.write('Хичээлийн жил (сүүлийн дүнгээр) → бэлэн хос:')
            for sy in sorted(by_sy, key=lambda s: (s is None, s)):
                self.stdout.write(f'  {sy} {names.get(sy, "-"):<10} {by_sy[sy]:>5}')
            self._report_skipped(skipped)
            if not o['list_batches']:
                self.stdout.write(self.style.WARNING('\n--school-year өгнө үү (нэг багц = нэг хичээлийн жил).'))
            return

        batch_pairs = [p for p in pairs if p['sy'] == o['school_year']]
        batch_pairs.sort(key=lambda p: p['ph'])
        if o['limit']:
            batch_pairs = batch_pairs[:o['limit']]
        self._report_skipped(skipped)
        if not batch_pairs:
            self.stdout.write(self.style.WARNING('Энэ хичээлийн жилд нэгтгэх хос алга.'))
            return

        counts = _counts([p['ph'] for p in batch_pairs])
        want = Counter()
        for p in batch_pairs:
            want.update(counts[p['ph']])
        self.stdout.write(f'Багц: SchoolYear {o["school_year"]} · {len(batch_pairs)} хос · '
                          + ', '.join(f'{m.__name__} {want[m.__name__]}' for m, _ in MOVED_MODELS))
        if not o['apply']:
            for p in batch_pairs[:10]:
                self.stdout.write(f'  {p["cat"]} {p["ph"]} → {p["real"]}  {dict(counts[p["ph"]])}')
            self.stdout.write(self.style.WARNING('\nDry-run: санд өөрчлөлт ороогүй (--apply).'))
            return

        batch = f'{timezone.localtime():%Y%m%d-%H%M%S}-sy{o["school_year"]}'
        olys = self.apply(batch, batch_pairs)
        clear_caches(olys)
        self.stdout.write(self.style.SUCCESS(
            f'\nБагц {batch}: {len(batch_pairs)} хос нэгтгэгдлээ, тоо тулгалт зөв. '
            f'{len(olys)} олимпиадын кэш цэвэрлэв.\nБуцаах: python manage.py merge_placeholders --rollback {batch} --apply'))

    # --- бэлтгэх / шалгах -------------------------------------------------------

    def prepare(self, path, categories):
        try:
            with open(path, encoding='utf-8-sig', newline='') as f:
                rows = [r for r in csv.DictReader(f) if r['category'] in categories]
        except (OSError, KeyError) as e:
            raise CommandError(f'{path}: {e}')
        skipped = Counter()
        real_count = Counter(r['real_id'] for r in rows)
        ph_ids = [int(r['ph_id']) for r in rows]
        real_ids = [int(r['real_id']) for r in rows if r['real_id']]
        users = User.objects.in_bulk(ph_ids + real_ids)
        flags = dict(User.objects.filter(id__in=ph_ids + real_ids).values_list('id', 'data__is_placeholder'))
        merged = set(PlaceholderMerge.objects.filter(placeholder_id__in=ph_ids, rolled_back_at__isnull=True)
                     .values_list('placeholder_id', flat=True))
        olys = _olympiads(ph_ids + real_ids)
        sy_of = dict(Olympiad.objects.values_list('id', 'school_year_id'))

        pairs = []
        for r in rows:
            ph_id, real_id = int(r['ph_id']), int(r['real_id']) if r['real_id'] else None
            ph, real = users.get(ph_id), users.get(real_id)
            if ph_id in merged:
                skipped['өмнө_нэгтгэсэн'] += 1
            elif not ph or not real:
                skipped['хэрэглэгч_олдсонгүй'] += 1
            elif real_count[r['real_id']] > 1:
                skipped['бодит_давхар'] += 1
            elif not flags.get(ph_id):
                skipped['placeholder_биш_болсон'] += 1
            elif not ph.is_active:
                skipped['placeholder_идэвхгүй'] += 1
            elif flags.get(real_id) or not real.is_active or real.is_superuser:
                skipped['бодит_хэрэглэгч_тохирохгүй'] += 1
            elif olys[ph_id] & olys[real_id]:
                skipped['зөрчил_шинээр'] += 1
            elif not olys[ph_id]:
                skipped['өгөгдөлгүй'] += 1
            else:
                sys_ = [sy_of[x] for x in olys[ph_id] if sy_of.get(x)]
                pairs.append({'ph': ph_id, 'real': real_id, 'cat': r['category'], 'reason': r['reason'],
                              'sy': max(sys_) if sys_ else None, 'olys': sorted(olys[ph_id])})
        return pairs, skipped

    def _report_skipped(self, skipped):
        if skipped:
            self.stdout.write('Алгассан: ' + ', '.join(f'{k} {v}' for k, v in skipped.most_common()))

    # --- хэрэгжүүлэх -------------------------------------------------------------

    @transaction.atomic
    def apply(self, batch, pairs):
        totals_before = _totals()
        ids = [p['ph'] for p in pairs] + [p['real'] for p in pairs]
        before = _counts(ids)
        # Гүйлтийн үеийн өөрчлөлтөөс хамгаалж мөрүүдийг түгжинэ
        list(User.objects.select_for_update().filter(id__in=ids).values_list('id', flat=True))
        all_olys = set()
        for p in pairs:
            moved = {}
            for model, f in MOVED_MODELS:
                qs = model.objects.filter(**{f'{f}_id': p['ph']})
                moved[model.__name__] = sorted(qs.values_list('id', flat=True))
                qs.update(**{f'{f}_id': p['real']})
            PlaceholderMerge.objects.create(batch=batch, placeholder_id=p['ph'], real_id=p['real'],
                                            category=p['cat'], reason=p['reason'], moved=moved,
                                            olympiad_ids=p['olys'], placeholder_was_active=True)
            User.objects.filter(id=p['ph']).update(is_active=False)
            all_olys.update(p['olys'])

        # Тоо тулгалт — нэг ч зөрвөл бүх багц буцна
        after = _counts(ids)
        errors = []
        if _totals() != totals_before:
            errors.append(f'нийт тоо өөрчлөгдсөн: {totals_before} → {_totals()}')
        for p in pairs:
            if sum(after[p['ph']].values()):
                errors.append(f'{p["ph"]}: placeholder-т өгөгдөл үлдсэн {dict(after[p["ph"]])}')
            expect = before[p['real']] + before[p['ph']]
            if after[p['real']] != expect:
                errors.append(f'{p["real"]}: {dict(after[p["real"]])} ≠ хүлээгдсэн {dict(expect)}')
        if errors:
            raise CommandError('Тоо тулгалт зөрсөн, багц буцаагдлаа:\n  ' + '\n  '.join(errors[:20]))
        return all_olys

    # --- буцаах ------------------------------------------------------------------

    def rollback(self, batch, apply):
        merges = list(PlaceholderMerge.objects.filter(batch=batch, rolled_back_at__isnull=True))
        if not merges:
            raise CommandError(f'{batch}: буцаах идэвхтэй нэгтгэл алга')
        n = Counter()
        for m in merges:
            for k, v in m.moved.items():
                n[k] += len(v)
        self.stdout.write(f'Багц {batch}: {len(merges)} хос · ' + ', '.join(f'{k} {v}' for k, v in n.items()))
        if not apply:
            self.stdout.write(self.style.WARNING('Dry-run: буцаахын тулд --apply.'))
            return
        olys = self._rollback(merges)
        clear_caches(olys)
        self.stdout.write(self.style.SUCCESS(f'Багц {batch} буцаагдлаа.'))

    @transaction.atomic
    def _rollback(self, merges):
        models = {m.__name__: (m, f) for m, f in MOVED_MODELS}
        now = timezone.now()
        olys = set()
        for m in merges:
            for name, ids in m.moved.items():
                model, f = models[name]
                done = model.objects.filter(id__in=ids, **{f'{f}_id': m.real_id}).update(**{f'{f}_id': m.placeholder_id})
                if done != len(ids):
                    raise CommandError(f'{m}: {name} {len(ids)}-аас {done} нь л бодит хэрэглэгч дээр байна '
                                       f'(дараа нь өөрчлөгдсөн?) — буцаалт зогслоо, санд өөрчлөлт ороогүй')
            User.objects.filter(id=m.placeholder_id).update(is_active=m.placeholder_was_active)
            m.rolled_back_at = now
            m.save(update_fields=['rolled_back_at'])
            olys.update(m.olympiad_ids)
        return olys
