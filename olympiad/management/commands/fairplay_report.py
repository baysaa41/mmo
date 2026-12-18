"""
I давааны шударга оролцооны тайлан (XeLaTeX → PDF) + бүх сэжигтэй хосын Excel.

Ашиглах:
    python manage.py fairplay_report                       # хамгийн сүүлийн I даваа
    python manage.py fairplay_report --olympiads 279 280 281 282
    python manage.py fairplay_report --province 22         # зөвхөн нэг аймаг/дүүрэг
    python manage.py fairplay_report --no-names            # сурагчийн нэргүй (ID-тай)

Арга зүй: olympiad/fairplay.py
"""

import datetime
import os
import subprocess
from collections import defaultdict

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

import numpy as np

from olympiad import fairplay as fp

RISK_NAMES = {-1: 'Шинжлээгүй', 0: 'Хэвийн', 1: 'Бага', 2: 'Дунд', 3: 'Өндөр'}
RISK_COLORS = {-1: 'riskna', 0: 'risk0', 1: 'risk1', 2: 'risk2', 3: 'risk3'}
UB_ZONE = 5
MAX_CLUSTER_ROWS = 18


def tex(s):
    """LaTeX тусгай тэмдэгтүүдийг escape хийнэ."""
    if s is None:
        return ''
    s = str(s)
    rep = {
        '\\': r'\textbackslash{}', '&': r'\&', '%': r'\%', '$': r'\$', '#': r'\#',
        '_': r'\_', '{': r'\{', '}': r'\}', '~': r'\textasciitilde{}',
        '^': r'\textasciicircum{}', '"': "''", '\n': ' ',
    }
    return ''.join(rep.get(ch, ch) for ch in s)


def short_province(name):
    """Хүснэгт/графикт багтаах богино нэр: «аймаг», «дүүрэг» үгийг хасна."""
    for suf in (' аймаг', ' дүүрэг'):
        if name.endswith(suf):
            return name[:-len(suf)]
    return name


def pct(x, d=1):
    return f'{100 * x:.{d}f}\\%'


def num(x):
    return f'{x:,}'.replace(',', '\u2009')


class Command(BaseCommand):
    help = 'I давааны шударга оролцооны тайланг XeLaTeX-ээр бэлтгэнэ'

    def add_arguments(self, parser):
        parser.add_argument('--olympiads', nargs='+', type=int,
                            help='Олимпиадын ID-ууд (default: сүүлийн хичээлийн жилийн I даваа)')
        parser.add_argument('--province', type=int, help='Зөвхөн энэ аймаг/дүүргийн тайлан (аймгийн удирдлагад)')
        parser.add_argument('--school', type=int, help='Зөвхөн энэ сургуулийн тайлан (сургуулийн удирдлагад)')
        parser.add_argument('--zone', type=int, help='Бүсийн нэгдсэн тайлан (5 = Улаанбаатар хотын бүх дүүрэг)')
        parser.add_argument('--all-schools', action='store_true',
                            help='Оролцсон бүх сургуулийн тайланг <out>/schools/ дотор гаргана')
        parser.add_argument('--all-provinces', action='store_true',
                            help='Бүх аймаг/дүүргийн тайланг <out>/provinces/ дотор гаргана')
        parser.add_argument('--only', nargs='+', type=int, help='--all-schools/--all-provinces-ийг эдгээр ID-аар хязгаарлана')
        parser.add_argument('--jobs', type=int, default=6, help='Зэрэг ажиллах xelatex-ийн тоо')
        parser.add_argument('--out', default=os.path.join(settings.BASE_DIR, 'reports', 'fairplay'))
        parser.add_argument('--no-names', action='store_true', help='Сурагчийн нэрийг гаргахгүй')
        parser.add_argument('--detail-risk', type=int, default=None,
                            help='Хавсралтад дэлгэрэнгүй гаргах эрсдлийн доод түвшин '
                                 '(default: улс/аймагт 3 = өндөр, сургуульд 1 = бага)')
        parser.add_argument('--no-pdf', action='store_true', help='Зөвхөн .tex үүсгэнэ')

    # ------------------------------------------------------------------
    def handle(self, *args, **o):
        from olympiad.models import Olympiad
        from accounts.models import Province, Zone
        from schools.models import School

        if o['olympiads']:
            olys = list(Olympiad.objects.filter(id__in=o['olympiads']).select_related('level', 'school_year'))
        else:
            last = Olympiad.objects.filter(round=1, type=1).exclude(school_year=None) \
                .order_by('-start_time').first()
            if not last:
                raise CommandError('I давааны олимпиад олдсонгүй')
            olys = list(Olympiad.objects.filter(round=1, type=1, school_year=last.school_year,
                                                start_time=last.start_time)
                        .select_related('level', 'school_year'))
        olys.sort(key=lambda x: x.level_id or 0)
        if not olys:
            raise CommandError('Олимпиад олдсонгүй')
        if sum(bool(o[k]) for k in ('school', 'province', 'zone', 'all_schools', 'all_provinces')) > 1:
            raise CommandError('--school/--province/--zone/--all-* -ийн зөвхөн нэгийг өгнө')

        self.with_names = not o['no_names']
        self.generated_at = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
        self.all_levels = []
        for ol in olys:
            self.stdout.write(f'Шинжилж байна: {ol.id} {ol.name} {ol.level}')
            R = fp.analyze(ol.id)
            R['olympiad'] = ol
            R['level'] = ol.level.name.split()[0] if ol.level else str(ol.id)
            R['level_full'] = ol.level.name if ol.level else str(ol.id)
            c = R['calibration']
            self.stdout.write(f"  N={R['N']}, хос={c['within_pairs']}, сэжигтэй={c['within_flag']}, "
                              f"null={c['null_pairs']} (flag {c['null_flag']})")
            self.all_levels.append(R)

        tag = olys[0].name.split(',')[0].replace(' ', '').replace('-', '')
        scopes = []  # (school, province, zone, out_dir, suffix)
        if o['all_schools'] or o['all_provinces']:
            sids = {s['school_id'] for R in self.all_levels for s in R['schools']}
            pids = {s['province_id'] for R in self.all_levels for s in R['schools']} - {0}
            if o['only']:
                sids &= set(o['only'])
                pids &= set(o['only'])
            if o['all_schools']:
                d = os.path.join(o['out'], 'schools')
                for sc in School.objects.filter(id__in=sids).select_related('province').order_by('id'):
                    scopes.append((sc, None, None, d, f'_s{sc.id}'))
            else:
                d = os.path.join(o['out'], 'provinces')
                for pr in Province.objects.filter(id__in=pids).order_by('id'):
                    scopes.append((None, pr, None, d, f'_p{pr.id}'))
        else:
            sc = School.objects.select_related('province').get(id=o['school']) if o['school'] else None
            pr = Province.objects.get(id=o['province']) if o['province'] else None
            zn = Zone.objects.get(id=o['zone']) if o['zone'] else None
            suffix = (f'_s{sc.id}' if sc else f'_p{pr.id}' if pr else f'_z{zn.id}' if zn else '')
            scopes.append((sc, pr, zn, o['out'], suffix))

        bases = []
        for sc, pr, zn, d, suffix in scopes:
            self.school, self.province, self.zone = sc, pr, zn
            self.levels = list(self.all_levels)
            if not self.national:
                # тухайн хүрээнд оролцогчгүй ангиллыг хасна
                self.levels = [R for R in self.levels if self.school_rows(R)]
                if not self.levels:
                    self.stderr.write(f'Оролцогчгүй: {suffix}')
                    continue
            os.makedirs(d, exist_ok=True)
            base = os.path.join(d, f'fairplay_{tag}_round1{suffix}')
            self.detail_risk = o['detail_risk'] if o['detail_risk'] is not None else (1 if self.school else 3)
            with open(base + '.tex', 'w', encoding='utf-8') as f:
                f.write(self.render())
            self.write_xlsx(base + '.xlsx')
            bases.append(base)
        self.stdout.write(f'TeX/Excel: {len(bases)} тайлан')

        if o['no_pdf']:
            return
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=max(1, o['jobs'])) as ex:
            errors = [e for e in ex.map(self.compile, bases) if e]
        for e in errors:
            self.stderr.write(e)
        if errors:
            raise CommandError(f'xelatex алдаа: {len(errors)} тайлан')
        for b in bases if len(bases) <= 5 else bases[:1]:
            self.stdout.write(self.style.SUCCESS(f'PDF: {b}.pdf'))
        if len(bases) > 5:
            self.stdout.write(self.style.SUCCESS(f'PDF: нийт {len(bases)} ({os.path.dirname(bases[0])})'))

    @staticmethod
    def compile(base):
        d, name = os.path.split(base)
        for ext in ('.aux', '.out', '.toc'):  # тасалдсан өмнөх ажиллагааны хагас файл
            try:
                os.remove(base + ext)
            except FileNotFoundError:
                pass
        for _ in range(2):  # longtable/лавлагаа зөв болохын тулд 2 удаа
            r = subprocess.run(['xelatex', '-interaction=nonstopmode', '-halt-on-error', name + '.tex'],
                               cwd=d, capture_output=True, text=True)
            if r.returncode != 0:
                return f'{base}: ' + r.stdout[-2000:]
        for ext in ('.aux', '.log', '.out', '.toc'):
            try:
                os.remove(base + ext)
            except FileNotFoundError:
                pass
        return None

    # ------------------------------------------------------------------
    # Өгөгдөл бэлтгэл
    # ------------------------------------------------------------------
    def in_scope(self, s):
        if self.school:
            return s['school_id'] == self.school.id
        if self.zone:
            return s['zone_id'] == self.zone.id
        return self.province is None or s['province_id'] == self.province.id

    @property
    def national(self):
        return self.school is None and self.province is None and self.zone is None

    @property
    def area(self):
        """Аймаг/дүүрэг эсвэл бүсийн (нэр, ctx-ийн түлхүүр, ID) — scores хэсэгт."""
        if self.zone:
            return ('Улаанбаатар хот' if self.zone.id == UB_ZONE else self.zone.name), 'zone', self.zone.id
        return short_province(self.province.name), 'prov', self.province.id

    def school_rows(self, R):
        return [s for s in R['schools'] if self.in_scope(s)]

    def level_summary(self, R):
        rows = self.school_rows(R)
        an = [s for s in rows if s['analyzed']]
        n_students = sum(s['n'] for s in rows)
        n_an = sum(s['n'] for s in an)
        flagged = sum(s['flag_students'] for s in rows)
        sids = {s['school_id'] for s in rows}
        pairs = [p for p in R['pairs'] if p['school_id'] in sids]
        risk = defaultdict(int)
        for s in an:
            risk[s['risk']] += 1
        return {
            'level': R['level'], 'students': n_students, 'schools': len(rows),
            'an_schools': len(an), 'an_students': n_an,
            'pairs': sum(s['pairs'] for s in rows), 'flag_pairs': len(pairs),
            'strong_pairs': sum(1 for p in pairs if p['logp'] >= 9),
            'flagged': flagged, 'share': flagged / n_students if n_students else 0,
            'dup': sum(1 for p in pairs if p['dup']),
            'risk': risk,
        }

    def province_table(self, zone_filter):
        """[(province_name, {level: agg}, total_agg)]"""
        agg = defaultdict(lambda: defaultdict(lambda: defaultdict(float)))
        names = {}
        for R in self.levels:
            for s in self.school_rows(R):
                if s['province_id'] == 0 or not zone_filter(s['zone_id']):
                    continue
                names[s['province_id']] = s['province_name']
                for key in (R['level'], 'all'):
                    a = agg[s['province_id']][key]
                    a['students'] += s['n']
                    a['schools'] += 1 if key != 'all' else 0
                    a['flagged'] += s['flag_students']
                    a['flag_pairs'] += s['flag_pairs']
                    a['ea_w'] += s['ea'] * s['n'] if s['analyzed'] else 0
                    a['an_n'] += s['n'] if s['analyzed'] else 0
                    if s['analyzed'] and s['risk'] >= 2:
                        a[f"r{s['risk']}"] += 1
        out = []
        for pid, levels in agg.items():
            for a in levels.values():
                a['share'] = a['flagged'] / a['students'] if a['students'] else 0
                a['ea'] = a['ea_w'] / a['an_n'] if a['an_n'] else 0
            out.append((names[pid], levels))
        out.sort(key=lambda x: -x[1]['all']['share'])
        return out

    # ------------------------------------------------------------------
    # LaTeX
    # ------------------------------------------------------------------
    def render(self):
        ol = self.levels[0]['olympiad']
        title = tex(ol.name.split(',')[0]) + ', I даваа'
        scope = (f'{tex(self.school.name)} ({tex(self.school.province.name)})' if self.school else
                 tex(self.province.name) if self.province else
                 tex(self.area[0]) if self.zone else 'Улсын хэмжээ')
        parts = [PREAMBLE, rf'''
\begin{{document}}
\begin{{titlepage}}
\centering
\vspace*{{3cm}}
{{\Large Математикийн олимпиадын хороо\par}}
\vspace{{1.5cm}}
{{\Huge\bfseries Дүн ба шударга оролцооны\\[4pt] тайлан\par}}
\vspace{{0.6cm}}
{{\LARGE {title}\par}}
\vspace{{0.4cm}}
{{\large {tex(ol.school_year.name if ol.school_year else '')} хичээлийн жил · {scope}\par}}
\vspace{{2.5cm}}
\begin{{tcolorbox}}[colback=risk3!8,colframe=risk3!70!black,width=0.86\textwidth,arc=2pt]
\small
\textbf{{Зөвхөн мэдээлэл.}} Тайлангийн шударга оролцооны хэсэг нь сурагчдын хариулт хоорондоо
хэвийн хэмжээнээс илүү ижил байгаа тохиолдлуудыг статистик аргаар тодорхойлсон
\emph{{мэдээлэл}} юм.
\textbf{{Энэ нь хэн нэгэн хуулсан гэдгийн нотолгоо огт биш бөгөөд сурагч,
багш, сургуульд шийтгэл ногдуулах үндэслэл болохгүй.}}

\medskip
Тайлангийн зорилго нь олимпиадыг илүү шударга зохион байгуулахад анхаарах
шаардлагатай газрыг аймаг, сургуулийн удирдлагад мэдээлж,
\textbf{{ирэх жилээс зохион байгуулалтаа сайжруулахад}} туслах явдал.

\medskip
\textbf{{Тайланг нийтэд түгээхгүй байхыг хүсье.}}
\end{{tcolorbox}}
\vfill
{{\large {self.generated_at[:10]}\par}}
\end{{titlepage}}
\tableofcontents
\clearpage
''']
        parts.append(self.sec_scores())
        parts.append('\\clearpage')
        parts.append(self.sec_summary())
        parts.append('\\clearpage')
        parts.append(self.sec_recommend())
        parts.append('\\clearpage')
        parts.append(self.sec_method())
        parts.append('\\clearpage')
        parts.append(self.sec_national())
        if self.national or self.zone:
            parts.append(self.sec_provinces())
        parts.append(self.sec_schools())
        parts.append(self.sec_details())
        parts.append('\\end{document}\n')
        return '\n'.join(parts)

    # -- 1. Хураангуй ----------------------------------------------------
    def sec_summary(self):
        sums = [self.level_summary(R) for R in self.levels]
        tot = {k: sum(s[k] for s in sums) for k in
               ('students', 'pairs', 'flag_pairs', 'strong_pairs', 'flagged', 'dup', 'an_schools')}
        risk_tot = defaultdict(int)
        for s in sums:
            for k, v in s['risk'].items():
                risk_tot[k] += v
        all_schools = {sc['school_id'] for R in self.levels for sc in self.school_rows(R)}

        rows = []
        for s in sums:
            rows.append(' & '.join([
                s['level'], num(s['students']), num(s['an_schools']), num(s['pairs']),
                num(s['flag_pairs']), num(s['strong_pairs']), num(s['dup']),
                num(s['flagged']), pct(s['share']),
                *[self.risk_cell(k, s['risk'].get(k, 0)) for k in (0, 1, 2, 3)],
            ]) + r' \\')
        share = tot['flagged'] / tot['students'] if tot['students'] else 0
        rows.append(r'\midrule \textbf{Нийт} & ' + ' & '.join([
            num(tot['students']), num(tot['an_schools']), num(tot['pairs']), num(tot['flag_pairs']),
            num(tot['strong_pairs']), num(tot['dup']), num(tot['flagged']), pct(share),
            *[self.risk_cell(k, risk_tot.get(k, 0)) for k in (0, 1, 2, 3)]]) + r' \\')

        calib_rows = []
        for R in self.levels:
            c = R['calibration']
            calib_rows.append(f"{R['level']}: {num(c['null_pairs'])} хосоос {c['null_flag']}")
        bullets = self.key_findings(sums)
        return rf'''
\section{{Шударга оролцооны хураангуй}}\label{{sec:fp}}
{self.summary_lead(tot, share, len(all_schools))}

\begin{{center}}\small
\setlength{{\tabcolsep}}{{3.5pt}}
\begin{{tabular}}{{l r r r r r r r r c c c c}}
\toprule
& & \multicolumn{{2}}{{c}}{{Шинжилсэн}} & \multicolumn{{3}}{{c}}{{Сэжигтэй хос}} &
\multicolumn{{2}}{{c}}{{Сурагч}} & \multicolumn{{4}}{{c}}{{Сургуулийн эрсдэл}} \\
\cmidrule(lr){{3-4}}\cmidrule(lr){{5-7}}\cmidrule(lr){{8-9}}\cmidrule(lr){{10-13}}
Ангилал & Оролцогч & Сургууль & Хос & Бүгд & Хүчтэй & Давхар & Тоо & Хувь &
Хэвийн & Бага & Дунд & Өндөр \\
\midrule
{chr(10).join(rows)}
\bottomrule
\end{{tabular}}
\end{{center}}

\paragraph{{Хуурамч дохионы шалгалт.}} Хоорондоо хуулах боломжгүй
(өөр аймаг/дүүргийн) санамсаргүй хосуудыг ижил аргаар шалгахад
сэжигтэй гэж тэмдэглэгдсэн нь: {'; '.join(calib_rows)}.
Өөрөөр хэлбэл энэ тайланд гарсан дохио санамсаргүй давхцлаас үүсэх магадлал
маш бага (дэлгэрэнгүйг \ref{{sec:calib}}-р хэсгээс).

\paragraph{{Гол ажиглалт.}}
\begin{{itemize}}
{bullets}
\end{{itemize}}
'''

    def summary_lead(self, tot, share, n_schools):
        """Хураангуйн эхний догол мөр — 0 тохиолдолд тохирох өгүүлбэртэй."""
        where = '' if self.school else f'{n_schools} сургуулийн хүрээнд '
        text = (f"{self.scope_sentence()} I давааны {num(tot['students'])} оролцогчийн хариултыг "
                f"{where}хос хосоор нь харьцуулж, нийт {num(tot['pairs'])} хосыг шалгав. ")
        if tot['flag_pairs'] == 0:
            return text + ('Бие даан бодсон гэхэд хэт ижил хариулттай хос \\textbf{илрээгүй}.')
        text += (f"Эдгээрээс \\textbf{{{num(tot['flag_pairs'])}}} хос "
                 f"(\\textbf{{{num(tot['flagged'])}}} сурагч, оролцогчдын {pct(share)}) "
                 f"бие даан бодсон гэхэд хэт ижил хариулттай байна.")
        if tot['dup']:
            text += (f" Үүний {num(tot['dup'])} хос нь бүх хариулт нь ижил "
                     f"(дор хаяж 2 ижил буруу) «давхардсан хуудас» байна.")
        return text

    def scope_sentence(self):
        if self.school:
            return 'Танай сургуулийн'
        if self.province:
            return 'Танай аймаг, дүүргийн'
        if self.zone:
            return 'Нийслэлийн' if self.zone.id == UB_ZONE else 'Бүсийн'
        return 'Улсын хэмжээнд'

    def key_findings(self, sums):
        items = []
        top = max(sums, key=lambda s: s['share'])
        if not self.school:
            items.append(rf"\item Сэжигтэй хосод орсон сурагчийн хувь хамгийн өндөр ангилал: "
                         rf"\textbf{{{top['level']}}} ({pct(top['share'])}).")
        if self.national or self.zone:
            provs = self.province_table(lambda z: z != UB_ZONE)
            dists = self.province_table(lambda z: z == UB_ZONE)
            if provs:
                t = ', '.join(f"{tex(n)} ({pct(l['all']['share'])})" for n, l in provs[:3])
                items.append(rf'\item Хамгийн өндөр хувьтай аймгууд: {t}.')
            if dists:
                t = ', '.join(f"{tex(n)} ({pct(l['all']['share'])})" for n, l in dists[:3])
                items.append(rf'\item {"Нийслэлд" if self.national else "Хамгийн өндөр хувьтай дүүргүүд"}: {t}.')
        red = [(R['level'], s) for R in self.levels for s in self.school_rows(R)
               if s['analyzed'] and s['risk'] == 3]
        if self.school:
            for R in self.levels:
                for x in self.school_rows(R):
                    found = (rf"{x['n']} оролцогчоос {x['flag_students']} нь ({pct(x['flag_share'], 0)}) "
                             rf"сэжигтэй хосод орсон" if x['flag_students']
                             else rf"{x['n']} оролцогч, сэжигтэй хос илрээгүй")
                    items.append(
                        rf"\item \textbf{{{R['level']} ангилал}}: {found} "
                        rf"(улсын хэмжээнд оролцогчдын {pct(self.level_share_national(R))} нь сэжигтэй хосод орсон). "
                        rf"Хэвийн бус давхцал (ХБД) {pct(x['ea'])} "
                        rf"(улсын сургуулиудын дундаж {pct(self.level_ea_national(R))}). "
                        rf"Эрсдлийн түвшин: \colorbox{{{RISK_COLORS[x['risk']]}}}{{{RISK_NAMES[x['risk']]}}}."
                        + (r" Сэжигтэй хос илрээгүй ч сургууль даяар хариулт хэвийн хэмжээнээс илүү төстэй тул эрсдэл "
                           r"ХБД-ээр тогтоогдсон (\ref{sec:indicators}-р хэсгийг үзнэ үү)."
                           if x['risk'] > 0 and not x['flag_students'] else ''))
            items.append(r'\item Эдгээр үзүүлэлтийн тайлбарыг \ref{sec:indicators}-р хэсгээс үзнэ үү.')
            return '\n'.join(items)
        if red:
            items.append(rf'\item «Өндөр» эрсдэлтэй {len(red)} сургууль-ангиллын дэлгэрэнгүйг '
                         r'хавсралтад хариултын харьцуулалтын хамт үзүүлэв.')
        else:
            items.append(r'\item «Өндөр» эрсдэлтэй сургууль илрээгүй.')
        whole = [(lv, s) for lv, s in red if s['flag_share'] >= 0.8 and s['n'] >= 8]
        if whole:
            t = ', '.join(f"{tex(s['school_name'])} ({lv}, {s['n']})" for lv, s in whole[:6])
            items.append(rf'\item Бараг бүх сурагч нь нэг бүлэгт орсон (сургууль даяар ижил хариулттай) '
                         rf'тохиолдол: {t}' + (' гэх мэт.' if len(whole) > 6 else '.'))
        return '\n'.join(items)

    @staticmethod
    def level_ea_national(R):
        an = [s for s in R['schools'] if s['analyzed']]
        n = sum(s['n'] for s in an)
        return sum(s['ea'] * s['n'] for s in an) / n if n else 0

    @staticmethod
    def level_share_national(R):
        n = sum(s['n'] for s in R['schools'])
        return sum(s['flag_students'] for s in R['schools']) / n if n else 0

    def risk_cell(self, k, v):
        return rf'\cellcolor{{{RISK_COLORS[k]}}}{v}'

    # -- 2. Зөвлөмж ------------------------------------------------------
    def sec_recommend(self):
        if self.school:
            who = 'Танай сургуулийн'
            if max(x['risk'] for R in self.levels for x in self.school_rows(R)) <= 0:
                who = None
        elif self.province:
            who = 'Танай аймаг, дүүргийн'
        elif self.zone:
            who = self.scope_sentence()
        else:
            who = 'Зарим сургуулийн'
        if who is None:
            return rf"""
\section{{Тайланг хэрхэн ойлгох, ирэх жилд анхаарах зүйл}}
Танай сургуульд сурагчдын хариулт хэт ижил байх дохио илрээгүй. Олимпиадыг шударга
зохион байгуулсанд баярлалаа. Доорх зөвлөмжийг цаашид ч баримтлахыг хүсье.
{self.indicators()}
{self.advice()}
"""
        intro = f'{who} зарим сурагчийн хариулт хоорондоо бие даан бодсон гэхэд хэт ижил байна:'
        return rf"""
\section{{Тайланг хэрхэн ойлгох, ирэх жилд анхаарах зүйл}}
\subsection{{Энэ тайлан юу хэлж байна вэ}}
{intro}
ихэнхдээ \emph{{ижил буруу}} тоо, тэр дундаа улсын хэмжээнд цөөхөн хүүхэд бичсэн ховор буруу
тоо давхцаж байгаа. Ийм давхцал олимпиад явагдах үед сурагчид хоорондоо ярилцсан, хариулт
дамжуулсан, эсвэл хэн нэгэн хариулт хэлж өгсөн нөхцөлд ихэвчлэн үүсдэг.
Гэвч нэг багшаас ижил арга заалгасан, хариултыг системд оруулахдаа мөр давтсан
зэрэг өөр шалтгаанаар ч үүсч болно.

\begin{{tcolorbox}}[colback=accent!5,colframe=accent!60,arc=2pt]
\textbf{{Энэ мэдээлэл нь шийтгэл ногдуулах үндэслэл биш.}} Зорилго нь зөвхөн ирэх жилээс
олимпиадыг илүү шударга зохион байгуулахад анхаарах газрыг харуулах явдал.
\end{{tcolorbox}}
{self.indicators()}
{self.advice()}
"""

    def indicators(self):
        """Хоёр үзүүлэлтийн энгийн тайлбар (удирдлагад зориулсан)."""
        ea_all = [self.level_ea_national(R) for R in self.levels]
        ea_lo, ea_hi = min(ea_all), max(ea_all)
        rng = pct(ea_lo) if abs(ea_hi - ea_lo) < 0.002 else f"{100 * ea_lo:.1f}--{pct(ea_hi)}"
        return rf"""
\subsection{{Тайланд ашигласан хоёр үзүүлэлт}}\label{{sec:indicators}}
\paragraph{{1. Сэжигтэй хос.}} Нэг сургуулийн хоёр сурагчийн хариултыг бодлого бүрээр харьцуулна.
Хоёр сурагчийн түвшин, бодлогын хүндрэл, тухайн буруу хариулт улсын хэмжээнд хэр түгээмэл
болохыг харгалзаад, бие даан бодсон бол ийм олон ижил хариулт санамсаргүй гарах магадлал
\textbf{{саяд нэгээс бага}} байвал «сэжигтэй хос» гэж тэмдэглэнэ.

\paragraph{{2. Хэвийн бус давхцал (ХБД).}} Энэ нь нэг хосыг биш, тухайн сургуулийн нэг ангиллын
\emph{{бүх сурагчийг хамтад нь}} харсан үзүүлэлт юм. Сургуулийн сурагчдын хоёр хоёроор
авсан хос бүрийн хувьд:
\begin{{enumerate}}
\item бодит ижил хариултын тоог тоолно;
\item бие даан бодсон бол дунджаар хэдэн ижил хариулт гарах ёстойг (хүлээгдэх тоо) тооцно;
\item зөрүүг бодлогын тоонд хуваана.
\end{{enumerate}}
Бүх хосын дундаж нь ХБД болно.

\begin{{tcolorbox}}[colback=accent!5,colframe=accent!60,arc=2pt]
\textbf{{Жишээ.}} 10 бодлоготой ангилалд \textbf{{ХБД = 20\%}} гэдэг нь тухайн сургуулийн
дурын хоёр сурагч дунджаар 10 бодлогоос \textbf{{2}}-т нь бие даан бодсон гэхэд хүлээгдэхээс
илүү ижил хариулт өгсөн гэсэн үг.
\end{{tcolorbox}}

\begin{{itemize}}
\item \textbf{{ХБД $\approx 0\%$}} — давхцал хэвийн. Өөр аймгийн санамсаргүй хоёр сурагчийн хувьд ХБД яг 0 орчим гардаг.
\item \textbf{{Улсын сургуулиудын дундаж ХБД {rng}}} — нэг багшаас заалгасан сурагчид бие биетэйгээ
  бага зэрэг төстэй байх нь хэвийн.
\item \textbf{{ХБД $\ge 15\%$}} бол «Дунд», \textbf{{ХБД $\ge 25\%$}} бол «Өндөр» эрсдэл гэж үзнэ
  ({fp.EA_MIN_N}-аас цөөн оролцогчтой үед ХБД-г тооцохгүй, учир нь цөөн хүүхэдтэй үед санамсаргүй хэлбэлзэл их).
\end{{itemize}}

\textbf{{Яагаад хоёр үзүүлэлт хэрэгтэй вэ?}} Хоёр гурван сурагч хоорондоо хуулбал
«сэжигтэй хос» илэрнэ. Харин хэдэн бодлогын хариулт олон сурагчид тархсан (жишээ нь
ангиараа ярилцсан, хэн нэгэн хариулт хэлсэн) үед хос тус бүр тийм ч хэт ижил болохгүй тул
«сэжигтэй хос» илрэхгүй байж болно. Гэвч олон сурагч ижил бодлогод ижил хариулт өгсөн
тул ХБД өндөр гарна. Иймээс \emph{{сэжигтэй хос илрээгүй ч ХБД-ээр эрсдэл өндөр гарах}} боломжтой.
"""

    @staticmethod
    def advice():
        return r'''
\subsection{Ирэх жилээс анхаарах зүйл}
\begin{enumerate}
\item \textbf{Суудал:} нэг ширээнд нэг сурагч, сурагчдын хооронд зай гаргаж суулгах;
  нэг ангийн, ойр дотно сурагчдыг зэрэгцүүлэхгүй.
\item \textbf{Хяналт:} анги бүрт дор хаяж нэг хянагч байх, хянагч нь тухайн сурагчдад
  математик заадаггүй багш байвал илүү сайн.
\item \textbf{Хугацаа:} бодолтын хугацаанд сурагчдыг ангиас гаргахгүй, утас болон
  бусад төхөөрөмжийг хураах; хугацаа дуусмагц хариултын хуудсыг шууд хураах.
\item \textbf{Сэдвийн нууцлал:} сэдвийг эхлэх цагаас өмнө задлахгүй;
  олимпиадын үеэр багш нар бодлого бодож, хариулт хэлэхгүй.
\item \textbf{Хариулт оруулах:} сурагч бүрийн хариултыг өөрийнх нь хуудаснаас оруулах;
  мөр хуулж давхардуулахгүй (улсын хэмжээнд бүх хариулт нь яг ижил «давхардсан хуудас»
  нэлээд олон гарсан).
\item \textbf{Сурагчдад урьдчилан тайлбарлах:} олимпиад нь сурагчийн өөрийн чадварыг
  шалгах зорилготой бөгөөд бусдаас хуулах нь түүнд өөрт нь ашиггүй гэдгийг ойлгуулах.
\end{enumerate}
'''

    # -- 3. Арга зүй -----------------------------------------------------
    def sec_method(self):
        hist_plots = []
        for R in self.levels:
            h = R['hist']
            bins = h['bins']
            wtot = max(sum(h['within']), 1)
            ntot = max(sum(h['null']), 1)
            wc = ' '.join(f'({bins[i]:.1f},{max(v / wtot, 1e-7):.3g})' for i, v in enumerate(h['within']))
            nc = ' '.join(f'({bins[i]:.1f},{max(v / ntot, 1e-7):.3g})' for i, v in enumerate(h['null']))
            hist_plots.append(rf'''%
\begin{{tikzpicture}}
\begin{{semilogyaxis}}[width=0.43\textwidth,height=4.6cm,title={{{R['level']} ангилал}},
  xlabel={{$-\log_{{10}} p$}},ylabel={{хосын хувь}},ymin=1e-6,ymax=1,xmin=0,xmax=16,
  legend style={{font=\scriptsize,at={{(0.98,0.98)}},anchor=north east}},
  tick label style={{font=\scriptsize}},label style={{font=\scriptsize}},
  title style={{font=\small}}]
\addplot[const plot,draw=accent,thick] coordinates {{{wc}}};
\addplot[const plot,draw=gray,dashed,thick] coordinates {{{nc}}};
\draw[risk3,thick] (axis cs:6,1e-6) -- (axis cs:6,1);
\legend{{Нэг сургуулийн хос, Өөр аймгийн хос}}
\end{{semilogyaxis}}
\end{{tikzpicture}}''')
        calib = []
        for R in self.levels:
            c = R['calibration']
            calib.append(f"{R['level']} & {num(c['null_pairs'])} & {c['null_flag']} & "
                         f"{num(c['within_pairs'])} & {num(c['within_flag'])} & "
                         f"{c['within_flag'] / max(c['within_pairs'], 1) * 1e4:.1f} \\\\")
        return rf'''
\section{{Арга зүй}}
\subsection{{Тоо баримтын эх сурвалж}}
Тайлангийн бүх тоо, хүснэгт, графикийг олимпиадын системийн мэдээллийн сангаас
(сурагч бүрийн оруулсан хариулт) скриптээр автоматаар тооцсон; гараар бичсэн,
засварласан тоо байхгүй. Тооцоог дахин ажиллуулахад ижил үр дүн гарна.
Тооцоолсон огноо: {self.generated_at}.

\subsection{{Өмнөх аргачлалаас юугаараа сайжирсан бэ}}
Энэ шинжилгээ нь өмнөх жил ашигласан хуулалтын индексийн скрипт дээр суурилж,
доорх байдлаар сайжруулсан.
\begin{{center}}\small
\begin{{tabularx}}{{\textwidth}}{{>{{\raggedright}}p{{3.2cm}} X X}}
\toprule
& Өмнөх скрипт & Сайжруулсан \\
\midrule
Хамрах хүрээ & Сургууль бүрийн зөвхөн топ-10 сурагч, зөвхөн албан ёсны сургууль &
Бүх оролцогч, бүх сургууль (5-аас дээш сурагчтай сургуульд эрсдлийн үнэлгээ) \\
Давхцлын жин & Тогтмол коэффициент (зөв ижил $\times0.65$, буруу ижил $\times1$) &
Бие даан бодсон үед ижил хариулт гарах магадлалыг сурагч бүрийн түвшин,
бодлого бүрийн хүндрэл, \emph{{тухайн буруу тооны улсын хэмжээний түгээмэл байдал}}-аас тооцно \\
Түгээмэл буруу хариулт & Ялгахгүй (олон хүүхэд бичдэг «100» ба ховор «5236» адил) &
Түгээмэл алдаа давхцах нь сул, ховор тоо давхцах нь хүчтэй нотолгоо \\
Хоосон хариулт & Тооцоонд нөлөөлдөг & Зөвхөн хоёулаа бичсэн бодлогыг харьцуулна \\
Шийдвэрийн босго & Дур зоргын (CI $>0.7$) & Магадлалын тест ($p<10^{{-6}}$), хуурамч дохиог
өөр аймгийн хосоор эмпирикээр шалгасан \\
Үр дүн & Сургуулийн нэг индекс & Хос, бүлэг (cluster), сургууль, аймаг/дүүрэг, улсын түвшин;
давхардсан хуудас; сурагч бүрийн хариултын харьцуулалт \\
\bottomrule
\end{{tabularx}}
\end{{center}}

\subsection{{Хосын тест}}
Нэг сургуулийн $i$, $j$ сурагч бүрийн хувьд хоёулаа хариулт бичсэн $q$ бодлого
бүр дээр бие даан бодсон гэж үзвэл ижил хариулт гарах магадлал
\[
  P_q=\frac{{c_{{iq}}c_{{jq}}+w_{{iq}}w_{{jq}}\,\kappa_q(g_i,g_j)}}{{(1-b_{{iq}})(1-b_{{jq}})}},
\]
энд $c$, $w$, $b$ нь тухайн сурагч бусад бодлогоо хэдийг зөв бодсоноос
хамаарсан зөв, буруу, хоосон байх магадлал (улсын бүх оролцогчоос тооцсон),
$\kappa_q(g_i,g_j)=\sum_v f_{{q,g_i}}(v)f_{{q,g_j}}(v)$ нь онооны бүлэг $g$-д
буруу хариулт бичсэн хоёр хүүхэд \emph{{ижил буруу тоо}} бичих магадлал.
Ажиглагдсан ижил хариултын тоо $X$-ийн хувьд
$p=\Pr(X\ge x_{{\text{{obs}}}})$-ийг Poisson-binomial тархалтаар яг тооцно
(Generalized Binomial Test).
\begin{{itemize}}
\item \textbf{{Сэжигтэй хос}}: $p<10^{{-6}}$;\quad \textbf{{Хүчтэй}}: $p<10^{{-9}}$.
\item \textbf{{Давхардсан хуудас}}: бүх бодлогын хариулт ижил, дор хаяж 2 нь ижил буруу.
  Хуулсан, эсвэл хариултыг системд оруулахдаа нэг мөрийг давтсан, нэг сурагч давхар бүртгэгдсэн байж болно.
\item \textbf{{Бүлэг}}: сэжигтэй хосоор холбогдсон сурагчдын холбоост бүрэлдэхүүн.
\item \textbf{{Хэвийн бус давхцал (ХБД)}}: $\text{{ХБД}}=\frac{{1}}{{|H|}}\sum_{{(i,j)\in H}}\frac{{O_{{ij}}-E_{{ij}}}}{{K}}$,
  энд $H$ — сургуулийн бүх хос, $O_{{ij}}$ — ижил хариултын бодит тоо, $E_{{ij}}=\sum_q P_q$ — хүлээгдэх тоо,
  $K$ — бодлогын тоо (энгийн тайлбар \ref{{sec:indicators}}-р хэсэгт). Багш хариулт хэлсэн, бүгд нэг эх үүсвэрээс хуулсан зэрэг
  сургууль даяарх хэв маягийг хосын тестээс илүү мэдрэмтгий илрүүлнэ.
  Өөр аймгийн хосуудад ХБД $\approx 0$.
\end{{itemize}}

\subsection{{Хуурамч дохионы шалгалт}}\label{{sec:calib}}
Ижил аргаар өөр аймаг/дүүргийн санамсаргүй сурагчдын хосыг шалгав.
Тэд хоорондоо хуулах боломжгүй тул эдгээрт гарсан «сэжигтэй» хос бол хуурамч дохио юм.
\begin{{center}}\small
\begin{{tabular}}{{l r r r r r}}
\toprule
& \multicolumn{{2}}{{c}}{{Өөр аймгийн хос (null)}} & \multicolumn{{3}}{{c}}{{Нэг сургуулийн хос}} \\
\cmidrule(lr){{2-3}}\cmidrule(lr){{4-6}}
Ангилал & Хос & $p<10^{{-6}}$ & Хос & $p<10^{{-6}}$ & 10\,000 хосонд \\
\midrule
{chr(10).join(calib)}
\bottomrule
\end{{tabular}}
\end{{center}}
Доорх графикт хоёр төрлийн хосын $-\log_{{10}}p$ тархалтыг харьцуулав (улаан шугам — босго).
Өөр аймгийн хосуудын тархалт босгоос өмнө тасарч байхад нэг сургуулийн хосуудад
урт «сүүл» ажиглагдаж байгаа нь энэ хэсэг санамсаргүй бус давхцал гэдгийг харуулна.

\begin{{center}}
{(chr(10) + r'\hfill' + chr(10)).join(hist_plots[:2])}

{(chr(10) + r'\hfill' + chr(10)).join(hist_plots[2:4])}
\end{{center}}

\subsection{{Сургуулийн эрсдлийн түвшин}}
Сургуулийн нэг ангиллын ($\ge${fp.MIN_SCHOOL} сурагч) үнэлгээ
(ХБД-ийн шалгуурыг зөвхөн $\ge${fp.EA_MIN_N} сурагчтай үед хэрэглэнэ — цөөн сурагчтай үед хэт хэлбэлзэлтэй):
\begin{{center}}\small
\begin{{tabularx}}{{\textwidth}}{{>{{\columncolor{{risk3}}}}l X}}
\toprule
\textbf{{Өндөр}} & хамгийн том бүлэг $\ge5$ сурагч ба сэжигтэй сурагч $\ge20\%$; эсвэл $\ge3$ хүчтэй хос ба $\ge30\%$; эсвэл ХБД $\ge25\%$ \\
\rowcolor{{risk2}} \textbf{{Дунд}} & бүлэг $\ge3$; эсвэл $\ge1$ хүчтэй хос; эсвэл $\ge4$ сэжигтэй сурагч ба $\ge15\%$; эсвэл ХБД $\ge15\%$ \\
\rowcolor{{risk1}} \textbf{{Бага}} & дор хаяж нэг сэжигтэй хос; эсвэл ХБД $\ge8\%$ \\
\rowcolor{{risk0}} \textbf{{Хэвийн}} & дээрхийн аль нь ч биш \\
\bottomrule
\end{{tabularx}}
\end{{center}}

\subsection{{Анхааруулга}}
\begin{{itemize}}
\item Нэг багшаас ижил (заримдаа буруу) арга заалгасан, ихэр, хамт бэлтгэдэг сурагчид
  бие даан бодсон ч ижил хариулт өгч болно. Тест үүнийг бүрэн ялгахгүй.
\item Хариултыг багш Excel загвараар оруулсан тул оруулгын алдаа (мөр давтах, шилжүүлэх) мөн дохио өгнө.
\item 1-2 бодлого бодсон сурагчдын хувьд дохио хэзээ ч хүчтэй болохгүй — тест
  үүнийг автоматаар тооцдог тул цөөн бодлогын давхцал сэжигтэй гэж гарахгүй.
\item \textbf{{Энэ нь хуулсан гэдгийн нотолгоо биш, зөвхөн мэдээлэл. Үүний үндсэн дээр
  сурагч, багш, сургуульд шийтгэл ногдуулахгүй.}}
\end{{itemize}}
'''

    # -- 3. Улсын дүн ----------------------------------------------------
    def sec_national(self):
        rows = []
        for R in self.levels:
            s = self.level_summary(R)
            an = [x for x in self.school_rows(R) if x['analyzed']]
            n_an = sum(x['n'] for x in an) or 1
            ea = sum(x['ea'] * x['n'] for x in an) / n_an
            mc = max((x['max_cluster'] for x in an), default=0)
            rows.append(f"{tex(R['level_full'])} & {R['K']} & {R['nat_mean']:.2f} & "
                        f"{num(s['students'])} & {num(s['an_students'])} & {pct(s['share'])} & "
                        + (f"{pct(self.level_share_national(R))} & " if not self.national else '')
                        + f"{pct(ea)} & {mc} \\\\")
        return rf'''
\section{{{'Улсын хэмжээний' if self.national else 'Нэгдсэн'} үзүүлэлт}}
\begin{{center}}\small
\begin{{tabular}}{{l r r r r r {'' if self.national else 'r '}r r}}
\toprule
Ангилал & Бодлого & \makecell[r]{{Улсын\\дундаж}} & Оролцогч & Шинжилсэн & \makecell[r]{{Сэжигтэй\\сурагч}} & {'' if self.national else r'\makecell[r]{Улсын\\сэжигтэй} & '}\makecell[r]{{Дундаж\\ХБД}} & \makecell[r]{{Хамгийн\\том бүлэг}} \\
\midrule
{chr(10).join(rows)}
\bottomrule
\end{{tabular}}
\end{{center}}
«Шинжилсэн» — {fp.MIN_SCHOOL}-аас дээш оролцогчтой сургуулийн сурагчид (эрсдлийн түвшин тогтоосон).
Сэжигтэй сурагчийг бүх сургуульд (2-оос дээш сурагчтай) тоолсон.
'''

    # -- 4. Аймаг, дүүрэг ------------------------------------------------
    def sec_provinces(self):
        out = [r'\clearpage', r'\section{Дүүргийн түвшин}' if self.zone else r'\section{Аймаг, дүүргийн түвшин}']
        lv = [R['level'] for R in self.levels]
        for title, flt in (('Аймгууд', lambda z: z != UB_ZONE), ('Нийслэлийн дүүргүүд', lambda z: z == UB_ZONE)):
            data = self.province_table(flt)
            if not data:
                continue
            rows = []
            for name, levels in data:
                name = short_province(name)
                a = levels['all']
                cells = []
                for l in lv:
                    x = levels.get(l)
                    cells.append(self.share_cell(x['share']) if x else '--')
                rows.append(f"{tex(name)} & {int(a['students'])} & " + ' & '.join(cells) +
                            f" & {int(a['flagged'])} & {self.share_cell(a['share'])} & {pct(a['ea'])} & "
                            f"{int(a.get('r2', 0))} & {int(a.get('r3', 0))} \\\\")
            rdata = list(reversed(data))
            bars = ' '.join(f"({100 * l['all']['share']:.2f},{i})" for i, (n, l) in enumerate(rdata))
            sym = ','.join('{' + tex(short_province(n)) + '}' for n, _ in rdata)
            if len(out) > 2:
                out.append(r'\clearpage')
            out.append(rf'''
\subsection{{{title}}}
\begin{{center}}\small
\setlength{{\tabcolsep}}{{4pt}}
\begin{{tabular}}{{>{{\raggedright\arraybackslash}}p{{3.3cm}} r {'c ' * len(lv)}r c r r r}}
\toprule
& & \multicolumn{{{len(lv)}}}{{c}}{{Сэжигтэй сурагчийн хувь}} & \multicolumn{{3}}{{c}}{{Нийт}} & \multicolumn{{2}}{{c}}{{Эрсдэлтэй сургууль}} \\
\cmidrule(lr){{3-{2 + len(lv)}}}\cmidrule(lr){{{3 + len(lv)}-{5 + len(lv)}}}\cmidrule(lr){{{6 + len(lv)}-{7 + len(lv)}}}
Нэр & Оролцогч & {' & '.join(lv)} & Сэжигтэй & Хувь & ХБД & Дунд & Өндөр \\
\midrule
{chr(10).join(rows)}
\bottomrule
\end{{tabular}}
\end{{center}}
\begin{{center}}
\begin{{tikzpicture}}
\begin{{axis}}[xbar,width=0.75\textwidth,height={0.45 * len(data) + 1.5:.1f}cm,
  ytick={{0,...,{len(rdata) - 1}}},yticklabels={{{sym}}},y tick label style={{font=\scriptsize}},
  xlabel={{Сэжигтэй хосод орсон сурагчийн хувь (\%)}},xmin=0,bar width=6pt,
  tick label style={{font=\scriptsize}},label style={{font=\small}},
  nodes near coords,nodes near coords style={{font=\tiny}},
  every node near coord/.append style={{/pgf/number format/.cd,fixed,precision=1}},
  ymin=-0.7,ymax={len(rdata) - 0.3}]
\addplot[fill=accent!70,draw=accent] coordinates {{{bars}}};
\end{{axis}}
\end{{tikzpicture}}
\end{{center}}
''')
        out.append(r'''\noindent{\small
\textbf{Хувь}: тухайн аймаг/дүүргийн оролцогчдоос сэжигтэй хосод орсон сурагчийн эзлэх хувь.\\
\textbf{ХБД}: хэвийн бус давхцал (\ref{sec:indicators}-р хэсэг), сургуулиудын сурагчийн тоогоор жигнэсэн дундаж.\\
\textbf{Дунд, Өндөр}: тухайн эрсдлийн түвшинд орсон сургуулийн тоо (ангилал бүрийг тусад нь тоолсон).\\
\textbf{Өнгө}:
\colorbox{risk0}{$<5\%$} \colorbox{risk1}{$5$--$10\%$} \colorbox{risk2}{$10$--$15\%$} \colorbox{risk3}{$\ge 15\%$}.\par}''')
        return '\n'.join(out)

    def share_cell(self, share):
        k = 0 if share < 0.05 else 1 if share < 0.10 else 2 if share < 0.15 else 3
        return rf'\cellcolor{{{RISK_COLORS[k]}}}{100 * share:.1f}'

    # -- 5. Сургууль -----------------------------------------------------
    # -- Дүнгийн харьцуулалт ----------------------------------------------
    def score_ctx(self, R):
        """Ангиллын онооны массивууд: улс, аймаг, сургуулиар (кэштэй)."""
        if 'score_ctx' in R:
            return R['score_ctx']
        D = R['data']
        meta = {x['school_id']: x for x in R['schools']}
        sch = D['school']
        R['score_ctx'] = ctx = {
            'tot': D['total'].astype(float),
            'school': sch,
            'prov': np.array([meta[int(x)]['province_id'] if int(x) in meta else 0 for x in sch]),
            'zone': np.array([meta[int(x)]['zone_id'] if int(x) in meta else 0 for x in sch]),
            'C': D['C'],
        }
        ctx['top'] = max(float(np.quantile(ctx['tot'], 0.9)), 1.0)
        ctx['nat_sorted'] = np.sort(ctx['tot'])
        return ctx

    @staticmethod
    def score_stats(x, top):
        if len(x) == 0:
            return None
        return {'n': len(x), 'mean': float(x.mean()), 'median': float(np.median(x)),
                'max': float(x.max()), 'zero': float((x == 0).mean()), 'top': float((x >= top).mean())}

    @staticmethod
    def fmt_score(v):
        return f'{v:.0f}' if abs(v - round(v)) < 1e-9 else f'{v:.1f}'

    def stats_row(self, label, st):
        if not st:
            return f'{label} & -- & -- & -- & -- & -- & -- \\\\'
        return (f"{label} & {num(st['n'])} & {st['mean']:.2f} & {self.fmt_score(st['median'])} & "
                f"{self.fmt_score(st['max'])} & {pct(st['zero'])} & {pct(st['top'])} \\\\")

    def stats_head(self, R, first):
        top = self.fmt_score(self.score_ctx(R)['top'])
        return (rf"{first} & Оролцогч & Дундаж & Медиан & \makecell[r]{{Хамгийн\\их}} & "
                rf"\makecell[r]{{0 оноо\\авсан}} & \makecell[r]{{Улсын шилдэг\\10\%-д ($\ge${top})}} \\")

    def stats_table(self, R, rows):
        return '\n'.join([
            r'\begin{center}\small',
            r'\begin{tabular}{>{\raggedright\arraybackslash}p{4.6cm} r r r r r r}',
            r'\toprule', self.stats_head(R, ''), r'\midrule', *rows,
            r'\bottomrule', r'\end{tabular}', r'\end{center}'])

    def stats_longtable(self, R, rows, head):
        return '\n'.join([
            r'{\small',
            r'\begin{longtable}{>{\raggedright\arraybackslash}p{5.3cm} r r r r r r}',
            r'\toprule', self.stats_head(R, head), r'\midrule', r'\endhead', *rows,
            r'\bottomrule', r'\end{longtable}}'])

    def dist_chart(self, R, series):
        """series: [(нэр, оноо массив, өнгө)] — оноо тус бүрт хүрсэн сурагчийн хувь."""
        K = R['K']
        plots, legend = [], []
        for name, x, color in series:
            if len(x) == 0:
                continue
            cnt = np.bincount(np.clip(np.rint(x).astype(int), 0, K), minlength=K + 1)
            coords = ' '.join(f'({k},{100 * c / len(x):.2f})' for k, c in enumerate(cnt))
            plots.append(rf'\addplot[fill={color},draw=black!45] coordinates {{{coords}}};')
            legend.append('{' + tex(name) + '}')
        bw = 18.0 / max(len(plots), 1)
        return '\n'.join([
            r'\begin{center}', r'\begin{tikzpicture}',
            rf'\begin{{axis}}[ybar,width=\textwidth,height=5.2cm,bar width={bw:.1f}pt,'
            rf'xtick={{0,...,{K}}},xmin=-0.6,xmax={K + 0.6},ymin=0,'
            r'xlabel={Оноо},ylabel={Сурагчийн хувь (\%)},'
            r'tick label style={font=\scriptsize},label style={font=\small},'
            r'legend style={font=\scriptsize,at={(0.98,0.95)},anchor=north east},legend cell align=left]',
            *plots, r'\legend{' + ','.join(legend) + '}',
            r'\end{axis}', r'\end{tikzpicture}', r'\end{center}'])

    def problem_table(self, R, series):
        """Бодлого бүрийг зөв бодсон хувь. series: [(нэр, mask)]."""
        C = self.score_ctx(R)['C']
        K = R['K']
        rows = []
        for name, mask in series:
            if mask.any():
                rows.append(f'{tex(name)} & ' + ' & '.join(f'{100 * r:.0f}' for r in C[mask].mean(0)) + r' \\')
        return '\n'.join([
            r'\noindent\textbf{Бодлого бүрийг зөв бодсон сурагчийн хувь (\%).}',
            r'\begin{center}\small', r'\setlength{\tabcolsep}{3.6pt}',
            r'\begin{tabular}{>{\raggedright\arraybackslash}p{3.4cm} ' + 'r' * K + '}',
            r'\toprule', 'Бодлого & ' + ' & '.join(str(k + 1) for k in range(K)) + r' \\', r'\midrule',
            *rows, r'\bottomrule', r'\end{tabular}', r'\end{center}'])

    def school_rank_text(self, R, sid, pid):
        an = [x for x in R['schools'] if x['n'] >= fp.MIN_SCHOOL]
        me = next((x for x in an if x['school_id'] == sid), None)
        if not me:
            return (f'Тухайн ангилалд оролцогч {fp.MIN_SCHOOL}-аас цөөн тул сургуулиудын '
                    'дундаж оноогоор эрэмбэлээгүй.')
        nat = 1 + sum(1 for x in an if x['mean'] > me['mean'] + 1e-9)
        pr = [x for x in an if x['province_id'] == pid]
        prv = 1 + sum(1 for x in pr if x['mean'] > me['mean'] + 1e-9)
        return (f'{fp.MIN_SCHOOL} ба түүнээс дээш оролцогчтой сургуулиудыг дундаж оноогоор нь эрэмбэлэхэд '
                f'танай сургууль аймаг/дүүргийнхээ {len(pr)} сургуулиас \\textbf{{{prv}-р}}, '
                f'улсын {num(len(an))} сургуулиас \\textbf{{{num(nat)}-р}} байрт орсон.')

    def province_rank_text(self, R, pid):
        ctx = self.score_ctx(R)
        means = {p: float(ctx['tot'][ctx['prov'] == p].mean()) for p in set(ctx['prov'].tolist()) - {0}}
        if pid not in means:
            return ''
        r = 1 + sum(1 for v in means.values() if v > means[pid] + 1e-9)
        return (f'Аймаг, дүүргүүдийг (нийт {len(means)}) оролцогчдын дундаж оноогоор эрэмбэлэхэд '
                f'\\textbf{{{r}-р}} байрт орсон.')

    def sec_scores(self):
        out = [r'\section{Дүнгийн харьцуулалт}\label{sec:scores}',
               'Энэ хэсэгт оролцогчдын I давааны дүнг '
               + ('аймаг/дүүрэг болон улсын' if self.school else 'улсын' if (self.province or self.zone) else 'аймаг, дүүргээр нь')
               + ' дүнтэй харьцуулав. Энэ нь зөвхөн дүнгийн мэдээлэл бөгөөд шударга оролцооны '
               'үзүүлэлттэй шууд холбоогүй. «Улсын шилдэг 10\\%» гэдэг нь тухайн ангиллын улсын '
               'оролцогчдын дээд 10\\%-д орох оноо (тэнцүү оноотой олон сурагч байдаг тул хувь нь '
               'яг 10 биш байж болно). «0 оноо авсан» — нэг ч бодлого зөв бодоогүй сурагчийн хувь. '
               'Шударга оролцооны мэдээлэл \\ref{sec:fp}-р хэсгээс эхэлнэ.']
        for R in self.levels:
            out.append(self.scores_school(R) if self.school else
                       self.scores_province(R) if (self.province or self.zone) else self.scores_national(R))
        return '\n'.join(out)

    def scores_school(self, R):
        ctx = self.score_ctx(R)
        tot, top = ctx['tot'], ctx['top']
        sid, pid = self.school.id, self.school.province_id
        m_s, m_p = ctx['school'] == sid, ctx['prov'] == pid
        m_n = np.ones(len(tot), dtype=bool)
        pname = short_province(self.school.province.name)
        out = [rf"\subsection{{{tex(R['level_full'])} ангилал}}",
               self.stats_table(R, [self.stats_row('Танай сургууль', self.score_stats(tot[m_s], top)),
                                    self.stats_row(tex(pname), self.score_stats(tot[m_p], top)),
                                    self.stats_row('Улс', self.score_stats(tot, top))]),
               self.school_rank_text(R, sid, pid),
               self.dist_chart(R, [('Танай сургууль', tot[m_s], 'accent'),
                                   (pname, tot[m_p], 'accent!40'), ('Улс', tot, 'gray!40')]),
               self.problem_table(R, [('Танай сургууль', m_s), (pname, m_p), ('Улс', m_n)])]

        D = R['data']
        idx = np.nonzero(m_s)[0]
        idx = idx[np.argsort(-tot[idx], kind='stable')]
        nat = ctx['nat_sorted']
        prov = np.sort(tot[m_p])
        rows = []
        for no, i in enumerate(idx, 1):
            x = tot[i]
            r_sch = 1 + int((tot[idx] > x).sum())
            r_prov = 1 + len(prov) - int(np.searchsorted(prov, x, side='right'))
            r_nat = 1 + len(nat) - int(np.searchsorted(nat, x, side='right'))
            below = np.searchsorted(nat, x, side='left') / len(nat)
            name = tex(D['names'][i]) if self.with_names else f"ID {int(D['users'][i])}"
            rows.append(f"{no} & {name} & {self.fmt_score(x)} & {r_sch} & {r_prov} & "
                        f"{num(r_nat)} & {pct(below, 0)} \\\\")
        out += [r'\noindent\textbf{Сурагчдын дүн.} Байрыг оноогоор тогтоосон; тэнцүү оноотой сурагчид '
                r'ижил байртай. Сүүлийн багана — тухайн сурагчаас бага оноо авсан улсын оролцогчдын хувь.',
                r'{\small',
                r'\begin{longtable}{r >{\raggedright\arraybackslash}p{6cm} r r r r r}',
                r'\toprule',
                r'№ & Сурагч & Оноо & \makecell[r]{Сургуульд\\байр} & \makecell[r]{Аймаг/дүүрэгт\\байр} & '
                r'\makecell[r]{Улсад\\байр} & \makecell[r]{Улсын\\оролцогчдоос\\өндөр} \\',
                r'\midrule', r'\endhead', *rows, r'\bottomrule', r'\end{longtable}}']
        return '\n'.join(out)

    def scores_province(self, R):
        ctx = self.score_ctx(R)
        tot, top = ctx['tot'], ctx['top']
        pname, key, pid = self.area
        m_p = ctx[key] == pid
        m_n = np.ones(len(tot), dtype=bool)
        out = [rf"\subsection{{{tex(R['level_full'])} ангилал}}",
               self.stats_table(R, [self.stats_row(tex(pname), self.score_stats(tot[m_p], top)),
                                    self.stats_row('Улс', self.score_stats(tot, top))]),
               self.province_rank_text(R, pid) if key == 'prov' else self.district_table(R, m_p),
               self.dist_chart(R, [(pname, tot[m_p], 'accent'), ('Улс', tot, 'gray!40')]),
               self.problem_table(R, [(pname, m_p), ('Улс', m_n)])]
        rows = []
        schools = sorted(self.school_rows(R), key=lambda x: (-x['mean'], x['school_name']))
        for no, s in enumerate(schools, 1):
            st = self.score_stats(tot[ctx['school'] == s['school_id']], top)
            gray = r'\rowcolor{riskna}' if s['n'] < fp.MIN_SCHOOL else ''
            rows.append(gray + self.stats_row(f"{no}. {tex(s['school_name'])}", st))
        out.append(r'\noindent\textbf{Сургуулиуд} (дундаж оноогоор эрэмбэлэв; '
                   rf'\colorbox{{riskna}}{{саарал}} — {fp.MIN_SCHOOL}-аас цөөн оролцогчтой).')
        out.append(self.stats_longtable(R, rows, 'Сургууль'))
        return '\n'.join(out)

    def district_table(self, R, mask):
        """Бүсийн тайланд: дүүрэг бүрийн дүн (дундаж оноогоор)."""
        ctx = self.score_ctx(R)
        tot, top = ctx['tot'], ctx['top']
        names = {x['province_id']: x['province_name'] for x in self.school_rows(R) if x['province_id']}
        stats = [(p, self.score_stats(tot[ctx['prov'] == p], top)) for p in names]
        stats = sorted([x for x in stats if x[1]], key=lambda x: -x[1]['mean'])
        rows = [self.stats_row(f'{no}. {tex(short_province(names[p]))}', st) for no, (p, st) in enumerate(stats, 1)]
        rows.append(r'\midrule' + self.stats_row(rf'\textbf{{{tex(self.area[0])}}}', self.score_stats(tot[mask], top)))
        return '\n'.join([r'\noindent\textbf{Дүүргүүд} (дундаж оноогоор эрэмбэлэв).', self.stats_table(R, rows)])

    def scores_national(self, R):
        ctx = self.score_ctx(R)
        tot, top = ctx['tot'], ctx['top']
        names, zone = {}, {}
        for x in R['schools']:
            if x['province_id']:
                names[x['province_id']] = x['province_name']
                zone[x['province_id']] = x['zone_id']
        m_n = np.ones(len(tot), dtype=bool)
        out = [rf"\subsection{{{tex(R['level_full'])} ангилал}}",
               self.dist_chart(R, [('Улс', tot, 'accent')]),
               self.problem_table(R, [('Улс', m_n)])]
        for title, is_ub in (('Аймгууд', False), ('Нийслэлийн дүүргүүд', True)):
            stats = [(p, self.score_stats(tot[ctx['prov'] == p], top))
                     for p in names if (zone[p] == UB_ZONE) == is_ub]
            stats = sorted([x for x in stats if x[1]], key=lambda x: -x[1]['mean'])
            rows = [self.stats_row(f'{no}. {tex(short_province(names[p]))}', st)
                    for no, (p, st) in enumerate(stats, 1)]
            if rows:
                rows.append(r'\midrule' + self.stats_row(r'\textbf{Улс}', self.score_stats(tot, top)))
                out.append(rf'\noindent\textbf{{{title}}} (дундаж оноогоор эрэмбэлэв).')
                out.append(self.stats_longtable(R, rows, 'Нэр'))
        return '\n'.join(out)

    def sec_schools(self):
        lv = [R['level'] for R in self.levels]
        per_school = defaultdict(dict)
        meta = {}
        for R in self.levels:
            for s in self.school_rows(R):
                per_school[s['school_id']][R['level']] = s
                meta[s['school_id']] = s
        by_prov = defaultdict(list)
        for sid, levels in per_school.items():
            m = meta[sid]
            worst = max(x['risk'] for x in levels.values())
            flagged = sum(x['flag_students'] for x in levels.values())
            by_prov[(m['zone_id'] == UB_ZONE, m['province_name'])].append((worst, flagged, m['school_name'], levels))

        out = [r'''\clearpage
\section{Сургуулийн түвшин}
Аймаг/дүүрэг бүрийн сургуулиудыг эрсдлийн хамгийн өндөр түвшнээр нь эрэмбэлэв.
Нүд бүрт: \emph{оролцогч / сэжигтэй сурагч}, өнгө нь тухайн ангиллын эрсдлийн түвшин
(\colorbox{risk0}{Хэвийн} \colorbox{risk1}{Бага} \colorbox{risk2}{Дунд} \colorbox{risk3}{Өндөр}
\colorbox{riskna}{$<5$ сурагч}). ХБД — тухайн сургуулийн бүх ангиллын хамгийн их хэвийн бус давхцал (\ref{sec:indicators}-р хэсэг).
«Өндөр» түвшний сургуулиудын дэлгэрэнгүй хавсралтад бий.
''']
        col = 'r' * 0
        for (is_ub, pname) in sorted(by_prov):
            schools = sorted(by_prov[(is_ub, pname)], key=lambda x: (-x[0], -x[1], x[2]))
            rows = []
            for no, (worst, flagged, sname, levels) in enumerate(schools, 1):
                cells = []
                for l in lv:
                    x = levels.get(l)
                    if not x:
                        cells.append('')
                    else:
                        cells.append(rf"\cellcolor{{{RISK_COLORS[x['risk']]}}}{x['n']}/{x['flag_students']}")
                ea = max((x['ea'] for x in levels.values() if x['analyzed']), default=None)
                rows.append(f"{no} & {tex(sname)} & " + ' & '.join(cells) +
                            f" & {pct(ea, 0) if ea is not None else '--'} \\\\")
            out.append(rf'''
\subsection{{{tex(pname)}}}
{{\small
\begin{{longtable}}{{r p{{8.2cm}} {'c ' * len(lv)} r}}
\toprule
№ & Сургууль & {' & '.join(lv)} & ХБД \\
\midrule
\endhead
{chr(10).join(rows)}
\bottomrule
\end{{longtable}}}}
''')
        return '\n'.join(out)

    # -- 6. Хавсралт -----------------------------------------------------
    def sec_details(self):
        out = [r'''\clearpage
\appendix
\section{Эрсдэлтэй сургуулиудын дэлгэрэнгүй}
Сургууль-ангилал бүрт сэжигтэй бүлгүүдийн гишүүдийн хариултыг харьцуулав.
\colorbox{gray!15}{Саарал} — зөв хариулт; \textcolor{flag}{\textbf{улаан}} — бүлгийн
2 ба түүнээс дээш гишүүний бичсэн \emph{ижил буруу} хариулт; хар — бусад буруу; «·» — хоосон.
Хүснэгтийн доор хамгийн хүчтэй хосуудын жагсаалт ($-\log_{10}p$ их байх тусам санамсаргүй давхцах
магадлал бага). Бүх сэжигтэй хосын жагсаалт тайлантай хамт ирсэн Excel файлд бий.
''']
        shown = 0
        for R in self.levels:
            ol = R['olympiad']
            from olympiad.models import Problem
            key = {p.order: p.numerical_answer for p in Problem.objects.filter(olympiad=ol)}
            orders = sorted(key)
            D = R['data']
            row_of = {int(u): i for i, u in enumerate(D['users'])}
            schools = sorted([s for s in self.school_rows(R) if s['analyzed'] and s['risk'] >= self.detail_risk],
                             key=lambda s: (s['province_name'], -s['flag_share']))
            if not schools:
                continue
            shown += len(schools)
            out.append(rf"\subsection{{{tex(R['level_full'])} ангилал ({len(schools)} сургууль)}}")
            pairs_by_school = defaultdict(list)
            for p in R['pairs']:
                pairs_by_school[p['school_id']].append(p)
            for s in schools:
                out.append(self.school_detail(R, s, pairs_by_school[s['school_id']], key, orders, D, row_of))
        if not shown:
            out.append(r'\medskip\noindent\emph{Энэ хүрээнд дэлгэрэнгүй харуулах эрсдэлтэй тохиолдол илрээгүй.}')
        return '\n'.join(out)

    def school_detail(self, R, s, pairs, key, orders, D, row_of):
        K = R['K']
        head = (rf"\subsubsection*{{{tex(s['school_name'])} — {tex(s['province_name'])}, {R['level']}}}"
                rf"\addcontentsline{{toc}}{{subsubsection}}{{{tex(s['school_name'])} ({tex(s['province_name'])}, {R['level']})}}"
                + '\n' +
                rf"{{\small Оролцогч {s['n']}, дундаж {s['mean']:.1f}/{K} (улсын {R['nat_mean']:.1f}); "
                rf"сэжигтэй хос {s['flag_pairs']} (хүчтэй {s['strong_pairs']}, давхардсан хуудас {s['dup_sheets']}); "
                rf"сэжигтэй сурагч {s['flag_students']} ({pct(s['flag_share'], 0)}); "
                rf"хамгийн том бүлэг {s['max_cluster']}; ХБД {pct(s['ea'])}.\par}}" + '\n')
        blocks = [head]
        hdr = ' & '.join(str(o) for o in orders)
        keyrow = ' & '.join(rf'\textbf{{{key[o]}}}' if key[o] is not None else '' for o in orders)
        clusters = [c for c in s.get('clusters', []) if len(c) >= 2][:4]
        whole = not clusters
        if whole:  # зөвхөн ХБД-ээр эрсдэлтэй: сургуулийн бүх сурагчийг харуулна
            clusters = [[int(D['users'][i]) for i in range(len(D['users']))
                         if D['school'][i] == s['school_id']]]
        for c_no, cluster in enumerate(clusters, 1):
            idx = [row_of[u] for u in cluster]
            idx.sort(key=lambda i: -D['C'][i].sum())
            shown = idx[:MAX_CLUSTER_ROWS]
            # бүлгийн ижил буруу хариултууд
            shared = []
            for k in range(K):
                vals = [D['A'][i, k] for i in idx if D['A'][i, k] != fp.BLANK and not D['C'][i, k]]
                shared.append({v for v in vals if vals.count(v) >= 2})
            rows = []
            for i in shown:
                cells = []
                for k in range(K):
                    a = D['A'][i, k]
                    if a == fp.BLANK:
                        cells.append(r'\textcolor{gray}{·}')
                    elif D['C'][i, k]:
                        cells.append(rf'\cellcolor{{gray!15}}{a}')
                    elif a in shared[k]:
                        cells.append(rf'\textcolor{{flag}}{{\textbf{{{self.short(a)}}}}}')
                    else:
                        cells.append(self.short(a))
                name = tex(D['names'][i]) if self.with_names else ''
                rows.append(f"{D['users'][i]} & {name} & {int(D['C'][i].sum())} & " + ' & '.join(cells) + r' \\')
            more = (rf"\multicolumn{{{K + 3}}}{{l}}{{\footnotesize\emph{{… бүлгийн бусад {len(idx) - len(shown)} гишүүн Excel-д}}}} \\"
                    if len(idx) > len(shown) else '')
            blocks.append(rf'''
{{\scriptsize\setlength{{\tabcolsep}}{{2.6pt}}
\begin{{longtable}}{{r p{{3.6cm}} r {'c' * K}}}
\multicolumn{{{K + 3}}}{{l}}{{\small\textbf{{{'Сургуулийн бүх сурагч' if whole else f'Бүлэг {c_no}'}}} ({len(idx)} сурагч)}} \\
\toprule
ID & {'Нэр' if self.with_names else ''} & Оноо & {hdr} \\
\midrule
\multicolumn{{3}}{{r}}{{\emph{{Зөв хариулт}}}} & {keyrow} \\
\midrule
{chr(10).join(rows)}
{more}
\bottomrule
\end{{longtable}}}}''')
        top = sorted(pairs, key=lambda p: -p['logp'])[:8]
        if top:
            prow = []
            for p in top:
                tag = 'давхардсан' if p['dup'] else ''
                if p['same_name']:
                    tag += (', ' if tag else '') + 'ижил нэр'
                prow.append(f"{p['u1']} & {p['u2']} & {p['s1']}/{p['s2']} & {p['match']} & "
                            f"{p['wrong_match']} & {p['expected']:.1f} & {min(p['logp'], 99):.1f} & {tag} \\\\")
            blocks.append(rf'''
\begin{{center}}\scriptsize
\begin{{tabular}}{{r r c r r r r l}}
\toprule
ID 1 & ID 2 & Оноо & Ижил & Ижил буруу & Хүлээгдэх ижил & $-\log_{{10}}p$ & Тэмдэглэл \\
\midrule
{chr(10).join(prow)}
\bottomrule
\end{{tabular}}
\end{{center}}
''')
        return '\n'.join(blocks)

    @staticmethod
    def short(a):
        a = int(a)
        s = str(a)
        return s if len(s) <= 6 else s[:5] + '…'

    # ------------------------------------------------------------------
    def write_xlsx(self, path):
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
        wb = Workbook()
        ws = wb.active
        ws.title = 'Сургууль'
        ws.append(['Ангилал', 'Аймаг/дүүрэг', 'Сургууль', 'School ID', 'Оролцогч', 'Дундаж оноо',
                   'Сэжигтэй хос', 'Хүчтэй хос', 'Давхардсан хуудас', 'Сэжигтэй сурагч', 'Хувь',
                   'Том бүлэг', 'ХБД', 'Эрсдэл'])
        fills = {0: 'D9EAD3', 1: 'FFF2CC', 2: 'FCE5CD', 3: 'F4CCCC', -1: 'EEEEEE'}
        for R in self.levels:
            for s in sorted(self.school_rows(R), key=lambda s: (-s['risk'], -s['flag_share'])):
                ws.append([R['level'], s['province_name'], s['school_name'], s['school_id'], s['n'],
                           round(s['mean'], 2), s['flag_pairs'], s['strong_pairs'], s['dup_sheets'],
                           s['flag_students'], round(s['flag_share'], 3), s['max_cluster'],
                           round(s['ea'], 3), RISK_NAMES[s['risk']]])
                ws.cell(ws.max_row, 14).fill = PatternFill('solid', fgColor=fills[s['risk']])
        ws2 = wb.create_sheet('Сэжигтэй хос')
        ws2.append(['Ангилал', 'Аймаг/дүүрэг', 'Сургууль', 'ID 1', 'Нэр 1', 'Оноо 1', 'ID 2', 'Нэр 2', 'Оноо 2',
                    'Ижил', 'Ижил буруу', 'Хүлээгдэх ижил', '-log10 p', 'Бүлэг', 'Давхардсан', 'Ижил нэр',
                    'Хариулт 1', 'Хариулт 2'])
        for R in self.levels:
            sch = {s['school_id']: s for s in self.school_rows(R)}
            for p in sorted(R['pairs'], key=lambda p: -p['logp']):
                s = sch.get(p['school_id'])
                if not s:
                    continue
                fmt = lambda ans: ' '.join('·' if a == fp.BLANK else str(a) for a in ans)
                ws2.append([R['level'], s['province_name'], s['school_name'], p['u1'],
                            p['n1'] if self.with_names else '', p['s1'], p['u2'],
                            p['n2'] if self.with_names else '', p['s2'], p['match'], p['wrong_match'],
                            round(p['expected'], 2), round(min(p['logp'], 99), 1), p['cluster'],
                            'тийм' if p['dup'] else '', 'тийм' if p['same_name'] else '',
                            fmt(p['ans1']), fmt(p['ans2'])])
        ws3 = wb.create_sheet('Дүн')
        ws3.append(['Ангилал', 'Аймаг/дүүрэг', 'Сургууль', 'School ID', 'Оролцогч', 'Дундаж', 'Медиан',
                    'Хамгийн их', '0 оноо (хувь)', 'Улсын шилдэг 10%-д (хувь)', 'Шилдэг 10% босго'])
        for R in self.levels:
            ctx = self.score_ctx(R)
            for sc in sorted(self.school_rows(R), key=lambda x: (x['province_name'], -x['mean'])):
                st = self.score_stats(ctx['tot'][ctx['school'] == sc['school_id']], ctx['top'])
                if st:
                    ws3.append([R['level'], sc['province_name'], sc['school_name'], sc['school_id'], st['n'],
                                round(st['mean'], 2), st['median'], st['max'], round(st['zero'], 3),
                                round(st['top'], 3), ctx['top']])
        sheets = [ws, ws2, ws3]
        if self.school:
            ws4 = wb.create_sheet('Сурагчийн дүн')
            ws4.append(['Ангилал', 'ID', 'Нэр', 'Оноо', 'Сургуульд байр', 'Аймаг/дүүрэгт байр', 'Улсад байр',
                        'Улсын оролцогчдоос өндөр (хувь)'] +
                       [f'Б{k + 1}' for k in range(max(R['K'] for R in self.levels))])
            for R in self.levels:
                ctx = self.score_ctx(R)
                tot, D = ctx['tot'], R['data']
                m_s = ctx['school'] == self.school.id
                idx = np.nonzero(m_s)[0]
                idx = idx[np.argsort(-tot[idx], kind='stable')]
                prov = np.sort(tot[ctx['prov'] == self.school.province_id])
                nat = ctx['nat_sorted']
                for i in idx:
                    x = tot[i]
                    ws4.append([R['level'], int(D['users'][i]), D['names'][i] if self.with_names else '', x,
                                1 + int((tot[idx] > x).sum()),
                                1 + len(prov) - int(np.searchsorted(prov, x, side='right')),
                                1 + len(nat) - int(np.searchsorted(nat, x, side='right')),
                                round(float(np.searchsorted(nat, x, side='left') / len(nat)), 3)] +
                               [int(c) for c in ctx['C'][i]])
            sheets.append(ws4)
        for w in sheets:
            for c in w[1]:
                c.font = Font(bold=True)
            w.freeze_panes = 'A2'
        wb.save(path)


PREAMBLE = r'''
\documentclass[10pt,a4paper]{article}
\usepackage{fontspec}
\usepackage{polyglossia}
\setmainlanguage{mongolian}
\setmainfont{Noto Serif}
\setsansfont{Noto Sans}
\setmonofont{Noto Sans Mono}[Scale=0.9]
\newfontfamily\cyrillicfont{Noto Serif}
\newfontfamily\cyrillicfontsf{Noto Sans}
\newfontfamily\cyrillicfonttt{Noto Sans Mono}[Scale=0.9]
\usepackage[top=2cm,bottom=2cm,left=1.8cm,right=1.8cm]{geometry}
\usepackage[table]{xcolor}
\usepackage{booktabs,longtable,tabularx,array,amsmath,makecell}
\usepackage{pgfplots}
\pgfplotsset{compat=1.17}
\usepackage[most]{tcolorbox}
\usepackage{fancyhdr}
\usepackage{titlesec}
\usepackage[hidelinks]{hyperref}
\definecolor{accent}{HTML}{1F4E79}
\definecolor{risk0}{HTML}{D9EAD3}
\definecolor{risk1}{HTML}{FFF2CC}
\definecolor{risk2}{HTML}{FCE5CD}
\definecolor{risk3}{HTML}{F4CCCC}
\definecolor{riskna}{HTML}{EEEEEE}
\definecolor{flag}{HTML}{C62828}
\titleformat{\section}{\Large\bfseries\color{accent}}{\thesection}{0.6em}{}
\titleformat{\subsection}{\large\bfseries\color{accent}}{\thesubsection}{0.6em}{}
\pagestyle{fancy}
\fancyhf{}
\fancyhead[L]{\small Дүн ба шударга оролцооны тайлан}
\fancyhead[R]{\small Зөвхөн мэдээлэл · Нийтэд түгээхгүй}
\fancyfoot[C]{\small \thepage}
\setlength{\LTpre}{4pt}
\setlength{\LTpost}{4pt}
\setcounter{tocdepth}{2}
\renewcommand{\arraystretch}{1.12}
'''
