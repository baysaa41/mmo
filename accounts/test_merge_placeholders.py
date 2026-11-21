"""merge_placeholders (mmo-system-accounts, 7 хоног 3) — нэгтгэл, шалгалт, буцаалт."""
import csv
import os
import tempfile
from datetime import date
from io import StringIO
from unittest import mock

from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from accounts.models import PlaceholderMerge, Province, UserMeta
from olympiad.models import Award, Olympiad, Result, SchoolYear, ScoreSheet
from schools.models import School


class MergePlaceholdersTest(TestCase):
    def setUp(self):
        prov = Province.objects.create(name='Аймаг')
        self.school = School.objects.create(name='С1', province=prov)
        self.sy60 = SchoolYear.objects.create(id=60, name='2023-2024', start=date(2023, 8, 1), end=date(2024, 7, 31))
        self.sy61 = SchoolYear.objects.create(id=61, name='2024-2025', start=date(2024, 8, 1), end=date(2025, 7, 31))
        self.o60 = Olympiad.objects.create(name='ММО-60', school_year=self.sy60)
        self.o61 = Olympiad.objects.create(name='ММО-61', school_year=self.sy61)
        self.n = 0

    def user(self, placeholder=False, **kw):
        self.n += 1
        u = User.objects.create(username=f'u{self.n}', first_name='Нэр', last_name='Овог',
                                email='' if placeholder else f'u{self.n}@x.mn', **kw)
        UserMeta.objects.create(user=u, school=self.school, is_placeholder=placeholder,
                                placeholder_source='mmo60' if placeholder else '')
        return u

    def data(self, u, oly, results=2):
        for _ in range(results):
            Result.objects.create(contestant=u, olympiad=oly)
        Award.objects.create(contestant=u, olympiad=oly)
        ScoreSheet.objects.create(user=u, olympiad=oly, school=self.school)

    def csv(self, pairs):
        d = tempfile.mkdtemp()
        p = os.path.join(d, 'm.csv')
        with open(p, 'w', encoding='utf-8-sig', newline='') as f:
            w = csv.DictWriter(f, fieldnames=['category', 'reason', 'ph_id', 'real_id'])
            w.writeheader()
            for cat, ph, real in pairs:
                w.writerow({'category': cat, 'reason': 'нэр_овог_сургууль', 'ph_id': ph.id,
                            'real_id': real.id if real else ''})
        return p

    def run_cmd(self, *args):
        out = StringIO()
        call_command('merge_placeholders', *args, stdout=out)
        return out.getvalue()

    def snapshot(self):
        return {m.__name__: sorted(m.objects.values_list('id', f)) for m, f in
                ((Result, 'contestant_id'), (Award, 'contestant_id'), (ScoreSheet, 'user_id'))}

    def test_dry_run_changes_nothing(self):
        ph, real = self.user(True), self.user()
        self.data(ph, self.o60)
        before = self.snapshot()
        out = self.run_cmd('--csv', self.csv([('B', ph, real)]), '--school-year', '60')
        self.assertIn('Dry-run', out)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(PlaceholderMerge.objects.exists())

    def test_apply_moves_data_logs_and_rollback_restores(self):
        ph, real = self.user(True), self.user()
        self.data(ph, self.o60)
        self.data(real, self.o61, results=1)       # өөр олимпиад — зөрчилгүй
        before = self.snapshot()
        out = self.run_cmd('--csv', self.csv([('B', ph, real)]), '--school-year', '60', '--apply')
        self.assertIn('тоо тулгалт зөв', out)

        self.assertEqual(Result.objects.filter(contestant=ph).count(), 0)
        self.assertEqual(Result.objects.filter(contestant=real).count(), 3)
        self.assertEqual(Award.objects.filter(contestant=real).count(), 2)
        self.assertEqual(ScoreSheet.objects.filter(user=real).count(), 2)
        ph.refresh_from_db()
        self.assertFalse(ph.is_active)
        self.assertTrue(User.objects.filter(id=ph.id).exists())          # устгаагүй
        self.assertTrue(UserMeta.objects.get(user=ph).is_placeholder)
        m = PlaceholderMerge.objects.get()
        self.assertEqual((m.placeholder_id, m.real_id, m.category), (ph.id, real.id, 'B'))
        self.assertEqual(len(m.moved['Result']), 2)

        # Дахин ажиллуулахад давхар нэгтгэхгүй
        out = self.run_cmd('--csv', self.csv([('B', ph, real)]), '--school-year', '60', '--apply')
        self.assertIn('өмнө_нэгтгэсэн 1', out)
        self.assertEqual(PlaceholderMerge.objects.count(), 1)

        self.run_cmd('--rollback', m.batch, '--apply')
        self.assertEqual(self.snapshot(), before)
        ph.refresh_from_db()
        self.assertTrue(ph.is_active)
        m.refresh_from_db()
        self.assertIsNotNone(m.rolled_back_at)

    def test_unsafe_pairs_are_skipped(self):
        real_conf, ph_conf = self.user(), self.user(True)
        self.data(real_conf, self.o60)
        self.data(ph_conf, self.o60)                               # ижил олимпиад → зөрчил
        shared = self.user()
        ph_s1, ph_s2 = self.user(True), self.user(True)            # нэг бодит хэрэглэгч рүү хоёр
        self.data(ph_s1, self.o60)
        self.data(ph_s2, self.o61)
        not_ph, real3 = self.user(), self.user()                   # placeholder биш
        self.data(not_ph, self.o60)
        ph_c, real4 = self.user(True), self.user()                 # C ангилал
        self.data(ph_c, self.o60)
        ph_su, su = self.user(True), self.user(is_superuser=True)  # superuser рүү биш
        self.data(ph_su, self.o60)
        before = self.snapshot()
        out = self.run_cmd('--csv', self.csv([('B', ph_conf, real_conf), ('B', ph_s1, shared), ('B', ph_s2, shared),
                                              ('B', not_ph, real3), ('C', ph_c, real4), ('B', ph_su, su)]),
                           '--school-year', '60', '--apply')
        for reason in ('зөрчил_шинээр 1', 'бодит_давхар 2', 'placeholder_биш_болсон 1', 'бодит_хэрэглэгч_тохирохгүй 1'):
            self.assertIn(reason, out)
        self.assertIn('нэгтгэх хос алга', out)
        self.assertEqual(self.snapshot(), before)

    def test_batches_by_latest_school_year_and_limit(self):
        real1, real2, real3 = self.user(), self.user(), self.user()
        ph1, ph2, ph3 = self.user(True), self.user(True), self.user(True)
        self.data(ph1, self.o60)
        self.data(ph2, self.o60)
        self.data(ph3, self.o60)
        self.data(ph3, self.o61)                                   # сүүлийн дүн 61 → 61-ийн багц
        path = self.csv([('B', ph1, real1), ('B', ph2, real2), ('A', ph3, real3)])
        out = self.run_cmd('--csv', path, '--list-batches')
        self.assertRegex(out, r'60 2023-2024\s+2')
        self.assertRegex(out, r'61 2024-2025\s+1')
        self.run_cmd('--csv', path, '--school-year', '60', '--limit', '1', '--apply')
        self.assertEqual(list(PlaceholderMerge.objects.values_list('placeholder_id', flat=True)), [ph1.id])

    def test_count_mismatch_rolls_back_everything(self):
        ph, real = self.user(True), self.user()
        self.data(ph, self.o60)
        before = self.snapshot()
        with mock.patch('accounts.management.commands.merge_placeholders._totals',
                        side_effect=[{'Result': 1}, {'Result': 2}, {'Result': 2}]):
            with self.assertRaisesRegex(CommandError, 'Тоо тулгалт зөрсөн'):
                self.run_cmd('--csv', self.csv([('B', ph, real)]), '--school-year', '60', '--apply')
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(PlaceholderMerge.objects.exists())
        ph.refresh_from_db()
        self.assertTrue(ph.is_active)

    def test_rollback_refuses_if_data_changed_since(self):
        ph, real = self.user(True), self.user()
        self.data(ph, self.o60)
        self.run_cmd('--csv', self.csv([('B', ph, real)]), '--school-year', '60', '--apply')
        m = PlaceholderMerge.objects.get()
        other = self.user()
        Result.objects.filter(id=m.moved['Result'][0]).update(contestant=other)
        with self.assertRaisesRegex(CommandError, 'буцаалт зогслоо'):
            self.run_cmd('--rollback', m.batch, '--apply')
        self.assertEqual(Result.objects.filter(contestant=ph).count(), 0)   # хагас буцаалт хийгдээгүй
        m.refresh_from_db()
        self.assertIsNone(m.rolled_back_at)
