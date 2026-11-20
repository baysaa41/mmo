"""match_placeholders (mmo-system-accounts, 7 хоног 2) — ангилал ба dry-run."""
import csv
import os
import tempfile
from datetime import date
from io import StringIO

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase

from accounts.models import Province, UserMeta
from accounts.placeholder_matching import Person, grade_check, last_compatible, norm_name, norm_reg
from olympiad.models import Award, Olympiad, Result, SchoolYear
from schools.models import School


class NormalizeTest(SimpleTestCase):
    def test_norm_name(self):
        self.assertEqual(norm_name('Нандин-Эрдэнэ-system'), 'нандин-эрдэнэ')
        self.assertEqual(norm_name(' Бат – Эрдэнэ '), 'бат-эрдэнэ')
        self.assertEqual(norm_name('Г.'), 'г')

    def test_norm_reg(self):
        self.assertEqual(norm_reg('АБ12345678'), 'ab12345678')
        self.assertEqual(norm_reg('ab 12345678'), 'ab12345678')
        self.assertEqual(norm_reg('123'), '')
        self.assertEqual(norm_reg(''), '')

    def test_last_compatible(self):
        self.assertTrue(last_compatible('г', 'ганбаатар'))
        self.assertTrue(last_compatible('ганбаатар', 'ганбаатар'))
        self.assertFalse(last_compatible('д', 'ганбаатар'))
        self.assertFalse(last_compatible('гантулга', 'ганбаатар'))
        self.assertIsNone(last_compatible('', 'ганбаатар'))

    def test_grade_check(self):
        def p(obs=(), profile=None):
            return Person(1, 'u', 'a', 'b', 'a', 'b', 1, 1, '', '', grade_obs=list(obs), profile_grade=profile)
        # 2024-2025-д 8-р анги → 2026-2027-д 10
        self.assertEqual(grade_check(p([(8, 2024)]), p([(10, 2026)]), 2026), 'ok')
        self.assertEqual(grade_check(p([(8, 2024)]), p([(11, 2026)]), 2026), 'ok')
        self.assertEqual(grade_check(p([(8, 2024)]), p([(5, 2026)]), 2026), 'mismatch')
        self.assertEqual(grade_check(p([(8, 2024)]), p(), 2026), 'unknown')
        self.assertEqual(grade_check(p([(8, 2024)]), p(profile=14), 2026), 'mismatch')   # багш
        self.assertEqual(grade_check(p([(11, 2023)]), p(profile=13), 2026), 'ok')        # оюутан


class MatchPlaceholdersCommandTest(TestCase):
    def setUp(self):
        prov = Province.objects.create(name='Аймаг')
        self.s1 = School.objects.create(name='С1', province=prov)
        self.s2 = School.objects.create(name='С2', province=prov)
        sy = SchoolYear.objects.create(id=61, name='2024-2025', start=date(2024, 8, 1), end=date(2025, 7, 31))
        self.o1 = Olympiad.objects.create(name='О1', school_year=sy)
        self.o2 = Olympiad.objects.create(name='О2', school_year=sy)
        self.n = 0

    def user(self, first, last, school=None, placeholder=False, reg='', grade=None, result_in=None, **kw):
        self.n += 1
        u = User.objects.create(username=f'u{self.n}', first_name=first, last_name=last,
                                email='' if placeholder else f'u{self.n}@x.mn', **kw)
        UserMeta.objects.create(user=u, school=school, reg_num=reg, is_placeholder=placeholder,
                                placeholder_source='auto_user' if placeholder else '', grade_id=grade)
        for oly in ([result_in] if result_in else []):
            Result.objects.create(contestant=u, olympiad=oly, user_grade=0)
        return u

    def run_cmd(self, *extra):
        d = tempfile.mkdtemp()
        path = os.path.join(d, 'out.csv')
        out = StringIO()
        call_command('match_placeholders', '--out', path, *extra, stdout=out)
        with open(path, encoding='utf-8-sig') as f:
            rows = {r['ph_username']: r for r in csv.DictReader(f)}
        return rows, out.getvalue(), d

    def test_categories(self):
        o1, o2 = self.o1, self.o2
        # A — регистр
        real_a = self.user('Тэмүүлэн', 'Бат', self.s2, reg='УБ09123456')
        ph_a = self.user('Тэмүүлэн', 'Б', self.s1, placeholder=True, reg='ub09123456', result_in=o1)
        # B — нэр + бүтэн овог + сургууль
        real_b = self.user('Анужин', 'Ганбаатар', self.s1)
        ph_b = self.user('Анужин-system', 'Ганбаатар-system', self.s1, placeholder=True, result_in=o1)
        # C — зөвхөн овгийн эхний үсэг таарсан (#185: нотолгоо биш)
        real_i = self.user('Билгүүн', 'Болорбат', self.s1)
        ph_initial = self.user('Билгүүн', 'Б', self.s1, placeholder=True, result_in=o1)
        # C — олон нэр дэвшигч
        self.user('Болд', 'Дорж', self.s1)
        self.user('Болд', 'Дамдин', self.s1)
        ph_multi = self.user('Болд', 'Д', self.s1, placeholder=True, result_in=o1)
        # C — зөрчил: ижил олимпиадад хоёулаа дүнтэй
        self.user('Сарнай', 'Пүрэв', self.s1, result_in=o2)
        ph_conf = self.user('Сарнай', 'П', self.s1, placeholder=True, result_in=o2)
        # C — овоггүй placeholder
        self.user('Хулан', 'Очир', self.s1)
        ph_nolast = self.user('Хулан', '', self.s1, placeholder=True, result_in=o1)
        # C — fuzzy (нэг үсгийн алдаа)
        self.user('Энхбаатар', 'Сүх', self.s1)
        ph_fuzzy = self.user('Энхбатаар', 'С', self.s1, placeholder=True, result_in=o1)
        # D
        ph_d = self.user('Зулаа', 'Ж', self.s1, placeholder=True, result_in=o1)
        ph_noschool = self.user('Анужин', 'Г', None, placeholder=True, result_in=o1)
        # Өгөгдөлгүй placeholder — анхдагчаар алгасна
        ph_empty = self.user('Анужин', 'Г', self.s1, placeholder=True)

        before = (list(Result.objects.order_by('id').values_list('id', 'contestant_id')),
                  list(UserMeta.objects.order_by('pk').values_list('pk', 'is_placeholder')))
        rows, out, d = self.run_cmd('--sample-b', '5', '--seed', '1')

        cat = {u: r['category'] for u, r in rows.items()}
        self.assertEqual(cat[ph_a.username], 'A')
        self.assertEqual(rows[ph_a.username]['real_id'], str(real_a.id))
        self.assertEqual(cat[ph_b.username], 'B')
        self.assertEqual(rows[ph_b.username]['real_id'], str(real_b.id))
        self.assertEqual(cat[ph_initial.username], 'C')
        self.assertEqual(rows[ph_initial.username]['reason'], 'овгийн_үсэг')
        self.assertEqual(rows[ph_initial.username]['real_id'], str(real_i.id))
        self.assertEqual(cat[ph_multi.username], 'C')
        self.assertEqual(rows[ph_multi.username]['n_candidates'], '2')
        self.assertEqual(cat[ph_conf.username], 'C')
        self.assertEqual(rows[ph_conf.username]['conflict_olympiads'], str(o2.id))
        self.assertEqual(rows[ph_nolast.username]['reason'], 'овог_дутуу')
        self.assertEqual(rows[ph_fuzzy.username]['reason'], 'fuzzy')
        self.assertEqual(cat[ph_d.username], 'D')
        self.assertEqual(cat[ph_noschool.username], 'D')
        self.assertNotIn(ph_empty.username, rows)
        self.assertIn('өгөгдөлгүй алгассан 1', out)

        with open(os.path.join(d, 'out_B_sample.csv'), encoding='utf-8-sig') as f:
            self.assertEqual([r['ph_username'] for r in csv.DictReader(f)], [ph_b.username])

        # Dry-run: юу ч өөрчлөгдөөгүй
        after = (list(Result.objects.order_by('id').values_list('id', 'contestant_id')),
                 list(UserMeta.objects.order_by('pk').values_list('pk', 'is_placeholder')))
        self.assertEqual(before, after)

    def test_two_placeholders_claiming_same_real_go_to_c(self):
        self.user('Мөнх', 'Баяр', self.s1)
        p1 = self.user('Мөнх', 'Баяр', self.s1, placeholder=True, result_in=self.o1)
        p2 = self.user('Мөнх', 'Баяр', self.s1, placeholder=True, result_in=self.o2)
        rows, _, _ = self.run_cmd()
        for p in (p1, p2):
            self.assertEqual(rows[p.username]['category'], 'C')
            self.assertIn('бодит_давхар(2)', rows[p.username]['reason'])

    def test_grade_mismatch_goes_to_c(self):
        real = self.user('Ариунаа', 'Төмөр', self.s1)
        Result.objects.create(contestant=real, olympiad=self.o2, user_grade=3)   # 2024-д 3-р анги
        ph = self.user('Ариунаа', 'Төмөр', self.s1, placeholder=True)
        Result.objects.create(contestant=ph, olympiad=self.o1, user_grade=11)    # 2024-д 11-р анги
        rows, _, _ = self.run_cmd()
        self.assertEqual(rows[ph.username]['category'], 'C')
        self.assertEqual(rows[ph.username]['grade_check'], 'mismatch')
        self.assertEqual(rows[ph.username]['reason'], 'нэр_овог_сургууль+анги_зөрсөн')

    def test_staff_and_placeholders_are_not_candidates(self):
        self.user('Номин', 'Бат', self.s1, placeholder=True)            # өөр placeholder — бодит биш
        self.user('Номин', 'Бат', self.s1, is_superuser=True)
        ph = self.user('Номин', 'Бат', self.s1, placeholder=True, result_in=self.o1)
        rows, _, _ = self.run_cmd()
        self.assertEqual(rows[ph.username]['category'], 'D')

    def test_sample_exclude_skips_already_checked(self):
        phs = []
        for i, name in enumerate(['Алтан', 'Мөнгөн', 'Төмөр']):
            self.user(name, 'Дорж', self.s1)
            phs.append(self.user(name, 'Дорж', self.s1, placeholder=True, result_in=self.o1))
        d = tempfile.mkdtemp()
        checked = os.path.join(d, 'checked.csv')
        with open(checked, 'w', encoding='utf-8-sig', newline='') as f:
            w = csv.DictWriter(f, fieldnames=['ph_id'])
            w.writeheader()
            w.writerow({'ph_id': phs[0].id})
        rows, out, d2 = self.run_cmd('--sample-b', '10', '--sample-exclude', checked)
        with open(os.path.join(d2, 'out_B_sample.csv'), encoding='utf-8-sig') as f:
            got = {int(r['ph_id']) for r in csv.DictReader(f)}
        self.assertEqual(got, {phs[1].id, phs[2].id})
        self.assertIn('B-ийн 1 мөрийг өмнө шалгасан', out)
