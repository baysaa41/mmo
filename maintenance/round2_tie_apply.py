# ММО-63 II давааны I шат: нэмэлт (дотоод) шалгаруулалтаар сонгогдсон сурагчдыг DB-д оруулна.
# Ашиглах:  PICKS_CSV=/path/picks.csv venv/bin/python manage.py shell < maintenance/round2_tie_apply.py
#           APPLY=1 ... -> хадгална (анхдагч: dry-run, rollback)
# CSV багана: school_id, level (C/D/E/F), user_id, source
import csv
import os
from collections import Counter, defaultdict

from django.db import transaction

from olympiad.management.commands.first_to_second_by_school_quota import (
    OUR_PLACES, PLACE_SCHOOL, append_place,
)
from olympiad.models import Award, Olympiad, ScoreSheet
from olympiad.utils.group_management import ensure_olympiad_has_group

R1 = {'C': 279, 'D': 280, 'E': 281, 'F': 282}
APPLY = os.environ.get('APPLY') == '1'
PLACE = os.environ.get('PLACE', PLACE_SCHOOL)  # нэмэлт оролцогч: PLACE='2.1 нэмэлт эрх'
ALL_PLACES = tuple(OUR_PLACES) + ('2.1 нэмэлт эрх',)
rows = list(csv.DictReader(open(os.environ['PICKS_CSV'])))

problems = []
added = Counter()
per_school = defaultdict(int)
with transaction.atomic():
    groups = {lv: ensure_olympiad_has_group(Olympiad.objects.get(id=oid).next_round)[0] for lv, oid in R1.items()}
    for r in rows:
        lv = r['level']; uid = int(r['user_id']); oid = R1[lv]
        s = ScoreSheet.objects.filter(olympiad_id=oid, user_id=uid, is_official=True).first()
        if not s:
            problems.append((uid, lv, 'албан ёсны ScoreSheet алга')); continue
        if not (s.total and s.total > 0):
            problems.append((uid, lv, '0 оноо')); continue
        if Award.objects.filter(olympiad_id=oid, contestant_id=uid, place__in=ALL_PLACES).exists():
            problems.append((uid, lv, 'аль хэдийн эрхтэй')); continue
        Award.objects.create(olympiad_id=oid, contestant_id=uid, place=PLACE)
        s.prizes = append_place(s.prizes, PLACE)
        s.save(update_fields=['prizes'])
        groups[lv].user_set.add(uid)
        added[lv] += 1
        per_school[(s.school_id, lv)] += 1
    print('Нэмэгдсэн:', dict(added), 'нийт', sum(added.values()), '| сургууль×ангилал', len(per_school))
    print('Асуудал:', len(problems))
    for p in problems:
        print('  ', p)
    for lv, oid in R1.items():
        print(lv, 'Award', Award.objects.filter(olympiad_id=oid, place__in=ALL_PLACES).count(),
              'групп', groups[lv].user_set.count())
    if not APPLY:
        print('DRY RUN — rollback')
        transaction.set_rollback(True)
