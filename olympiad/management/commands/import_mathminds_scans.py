"""mathminds-ийн `export_to_mmo`-ийн гаргасан скан материалыг mmo олимпиад руу оруулах.

Оролцогч бүрт олимпиадын бодлого бүрийн Result-ийг (байхгүй бол state=0) үүсгэж, зургийг Upload болгон хадгалаад
зурагтай бодлогыг state=1 (Засагдаагүй) болгоно. Upload-ын файлын нэр `mm<SheetImage.id>_...` тул дахин
ажиллуулахад аль хэдийн орсон хуудсыг алгасна (шинээр нэмэгдсэн хуудас л орно).

Анхдагчаар DRY-RUN; бодитоор оруулахад --apply:
    venv/bin/python manage.py import_mathminds_scans 294 /tmp/x            # шалгах
    venv/bin/python manage.py import_mathminds_scans 294 /tmp/x --apply    # оруулах
"""
import json
import os
import re

from django.contrib.auth.models import User
from django.core.files import File
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from olympiad.models import Olympiad, Problem, Result, Upload

MM_RE = re.compile(r'/mm(\d+)_')


def _norm(s):
    return (s or '').strip().lower().replace('ё', 'е')


class Command(BaseCommand):
    help = 'mathminds-аас экспортолсон скан материалыг mmo олимпиадад оруулна'

    def add_arguments(self, parser):
        parser.add_argument('olympiad_id', type=int, help='mmo олимпиадын id')
        parser.add_argument('dir', help='export_to_mmo-ийн гаралтын хавтас')
        parser.add_argument('--apply', action='store_true', help='Бодитоор оруулах (анхдагч: dry-run)')
        parser.add_argument('--force-append', action='store_true',
                            help='mathminds-аас бус upload-тай бодлогод ч хуудас нэмэх (давхардаж болзошгүй)')

    def handle(self, olympiad_id, dir, apply, force_append, **opts):
        o = Olympiad.objects.filter(id=olympiad_id).first()
        if not o:
            raise CommandError(f'mmo олимпиад олдсонгүй: {olympiad_id}')
        manifest = json.load(open(os.path.join(dir, 'manifest.json')))
        probs = {p.order: p for p in Problem.objects.filter(olympiad=o)}
        need = set(range(1, manifest['problem_count'] + 1))
        if not need <= set(probs):
            raise CommandError(f'{o.name}: бодлого {sorted(need - set(probs))} алга (байгаа: {sorted(probs)})')
        self.stdout.write(f'→ {o.id} {o.name} ({manifest["olympiad"]}-аас)')

        # Өмнө нь орсон хуудас (дахин ажиллуулахад алгасах)
        done = set()
        for name in Upload.objects.filter(result__olympiad=o).values_list('file', flat=True):
            m = MM_RE.search('/' + os.path.basename(name))
            if m:
                done.add(int(m.group(1)))

        users = User.objects.in_bulk([p['mmo_id'] for p in manifest['participants']])
        missing = [f"№{p['no']} {p['last_name']} {p['first_name']} (mmo_id={p['mmo_id']})"
                   for p in manifest['participants'] if p['mmo_id'] not in users]
        if missing:
            raise CommandError(f'mmo-д хэрэглэгч олдсонгүй: {missing}')

        n_res = n_up = n_skip = 0
        warnings = []
        for p in manifest['participants']:
            u = users[p['mmo_id']]
            name_ok = _norm(u.first_name) == _norm(p['first_name'])
            by_p = {}
            for im in sorted(p['imgs'], key=lambda x: (x['page'] or 99, x['order'])):
                if im['id'] in done:
                    n_skip += 1
                else:
                    by_p.setdefault(im['p'], []).append(im)
            if not by_p:
                continue
            with transaction.atomic():
                for order, prob in sorted(probs.items()):
                    if order not in need:
                        continue
                    res = Result.objects.filter(contestant=u, olympiad=o, problem=prob).first()
                    ims = by_p.get(order, [])
                    if res and ims:
                        names = list(res.upload_set.values_list('file', flat=True))
                        foreign = [n for n in names if not MM_RE.search('/' + os.path.basename(n))]
                        if foreign and not force_append:
                            warnings.append(f"№{p['no']} {u.get_full_name()} Б{order}: mathminds-аас бусад "
                                            f"{len(foreign)} upload байгаа тул {len(ims)} хуудсыг АЛГАСАВ "
                                            f"(давхардахгүйн тулд; --force-append-аар нэмнэ)")
                            n_skip += len(ims)
                            ims = []
                        elif names:
                            warnings.append(f"№{p['no']} {u.get_full_name()} Б{order}: өмнөх upload-ын ард "
                                            f"{len(ims)} хуудас нэмэгдэнэ — дарааллыг шалга")
                    if not res:
                        n_res += 1
                        if apply:
                            res = Result.objects.create(contestant=u, olympiad=o, problem=prob, state=0)
                    for k, im in enumerate(ims, 1):
                        n_up += 1
                        if apply:
                            ext = os.path.splitext(im['file'])[1]
                            with open(os.path.join(dir, 'img', im['file']), 'rb') as fh:
                                Upload.objects.create(result=res, is_accepted=True, is_supplement=False,
                                                      file=File(fh, name=f"mm{im['id']}_{p['no']}_p{order}_{k}{ext}"))
                    if ims and apply and res.state == 0:
                        Result.objects.filter(pk=res.pk).update(state=1)
            flag = '' if name_ok else '  ⚠ НЭР ЗӨРҮҮТЭЙ'
            if not name_ok:
                warnings.append(f"№{p['no']}: mathminds «{p['last_name']} {p['first_name']}» ≠ mmo {u.id} «{u.get_full_name()}»")
            self.stdout.write(f"№{p['no']} {p['last_name']} {p['first_name']} → {u.id} {u.get_full_name()} "
                              f"{ {k: len(v) for k, v in sorted(by_p.items())} }{flag}")
        for w in warnings:
            self.stderr.write('⚠ ' + w)
        mode = 'APPLY' if apply else 'DRY-RUN (--apply-гүй)'
        self.stdout.write(self.style.SUCCESS(
            f'{mode}: шинэ Result {n_res}, Upload {n_up}, өмнө орсон тул алгассан {n_skip}'))
