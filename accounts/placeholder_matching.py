"""
Системийн түр (placeholder) бүртгэлийг бодит хэрэглэгчтэй тааруулах — mmo-system-accounts/ТӨЛӨВЛӨГӨӨ.md, 7 хоног 2.

Зөвхөн УНШИНА. Ангилал:
  A — reg_num (нормчилсон) яг нэг бодит хэрэглэгчтэй таарсан, нэр нийцтэй, зөрчилгүй, анги/он зөрөөгүй.
  B — нэр + БҮТЭН овог + сургууль яг нэг бодит хэрэглэгчтэй таарсан, зөрчилгүй, анги/он зөрөөгүй.
      (Зөвхөн овгийн эхний үсэг таарвал C «овгийн_үсэг».)
  C — нэр дэвшигч бий ч автоматаар шийдэхгүй (олон нэр дэвшигч, fuzzy, овог дутуу, зөрчил, анги зөрсөн...).
  D — нэр дэвшигч олдоогүй.

«Зөрчил» = ижил олимпиадад хоёулаа Result/Award/ScoreSheet-тэй (ТӨЛӨВЛӨГӨӨ 2.2 — гараар шийднэ).
"""
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field

from rapidfuzz import fuzz, process

FUZZY_THRESHOLD = 85          # нэрийн fuzzy (C ангилал; A-д регистр таарсан үед нэрийн шалгалт). Үсэг солигдол ≈ 89
GRADE_TOLERANCE = 1           # одоогийн тооцоолсон анги ±1
SCHOOL_GRADES = range(1, 13)  # Grade.id 1..12 = 1–12-р анги
STUDENT_GRADE = 13            # «Оюутан»
STAFF_GRADES = {14, 15, 16}   # Багш, БСУГ мэргэжилтэн, Комисс — сурагчийн хос байж болохгүй

CYR_TO_LAT = {
    'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'е': 'e', 'ё': 'yo', 'ж': 'j', 'з': 'z',
    'и': 'i', 'й': 'i', 'к': 'k', 'л': 'l', 'м': 'm', 'н': 'n', 'о': 'o', 'ө': 'o', 'п': 'p',
    'р': 'r', 'с': 's', 'т': 't', 'у': 'u', 'ү': 'u', 'ф': 'f', 'х': 'kh', 'ц': 'ts', 'ч': 'ch',
    'ш': 'sh', 'щ': 'sh', 'ъ': '', 'ы': 'i', 'ь': '', 'э': 'e', 'ю': 'yu', 'я': 'ya',
}


def norm_name(s):
    """«Нандин-Эрдэнэ-system» → «нандин-эрдэнэ». Цэг, зай, зураасны хувилбарыг нэгтгэнэ."""
    s = unicodedata.normalize('NFC', s or '').lower()
    s = re.sub(r'-?system\b', '', s)
    s = re.sub(r'[‐-―−]', '-', s)        # en/em dash → «-»
    s = s.replace('.', ' ')
    s = re.sub(r'\s*-\s*', '-', s)
    return re.sub(r'\s+', ' ', s).strip()


def norm_reg(s):
    """«АБ12345678» → «ab12345678»; хэлбэр буруу бол ''."""
    s = re.sub(r'\s+', '', (s or '').lower())
    if len(s) < 10:
        return ''
    prefix = ''.join(CYR_TO_LAT.get(ch, ch) for ch in s[:2])
    out = prefix + s[2:]
    return out if re.fullmatch(r'[a-z]{2,4}\d{8}', out) else ''


def last_compatible(a, b):
    """Овог нийцэх эсэх: хоёулаа бүтэн бол тэнцүү, аль нэг нь эхний үсэг бол үсэг нь таарна.
    Аль нэг нь хоосон бол None (мэдэхгүй)."""
    if not a or not b:
        return None
    if len(a) == 1 or len(b) == 1:
        return a[0] == b[0]
    return a == b


@dataclass
class Person:
    id: int
    username: str
    first: str            # norm_name
    last: str             # norm_name
    raw_first: str
    raw_last: str
    school_id: object
    province_id: object
    reg: str              # norm_reg
    raw_reg: str
    grade_obs: list = field(default_factory=list)   # [(анги 1..12, хичээлийн жилийн эхлэх он)]
    profile_grade: object = None                   # Grade.id
    olympiads: set = field(default_factory=set)
    source: str = ''
    last_login: object = None
    n_results: int = 0
    n_awards: int = 0
    n_sheets: int = 0

    def grade_now(self, current_year):
        """Одоогийн хичээлийн жилд тооцоолсон анги (сүүлийн ажиглалтаас), мэдэхгүй бол None."""
        if not self.grade_obs:
            return None
        g, y = max(self.grade_obs, key=lambda o: o[1])
        return g + (current_year - y)


def grade_check(ph, real, current_year):
    """'ok' | 'mismatch' | 'unknown'."""
    if real.profile_grade in STAFF_GRADES:
        return 'mismatch'
    a, b = ph.grade_now(current_year), real.grade_now(current_year)
    if b is None and real.profile_grade == STUDENT_GRADE and a is not None:
        return 'ok' if a >= 12 else 'mismatch'
    if a is None or b is None:
        return 'unknown'
    if a > 12 and b > 12:   # хоёулаа төгссөн
        return 'ok'
    return 'ok' if abs(a - b) <= GRADE_TOLERANCE else 'mismatch'


@dataclass
class Match:
    category: str
    reason: str
    placeholder: Person
    candidates: list
    real: object = None
    grade: str = ''
    conflict_olympiads: tuple = ()


class Matcher:
    """Бодит хэрэглэгчдийн индекс. placeholder бүрт classify() дуудна."""

    def __init__(self, reals, current_year):
        self.current_year = current_year
        self.by_id = {}
        self.by_reg = defaultdict(list)
        self.by_school_first = defaultdict(list)
        self.school_firsts = defaultdict(set)
        for r in reals:
            self.by_id[r.id] = r
            if r.reg:
                self.by_reg[r.reg].append(r)
            if r.school_id and r.first:
                self.by_school_first[(r.school_id, r.first)].append(r)
                self.school_firsts[r.school_id].add(r.first)

    def _finish(self, cat, reason, ph, cands, real):
        conflict = tuple(sorted(ph.olympiads & real.olympiads))
        grade = grade_check(ph, real, self.current_year)
        if conflict:
            return Match('C', f'{reason}+зөрчил', ph, cands, real, grade, conflict)
        if grade == 'mismatch':
            return Match('C', f'{reason}+анги_зөрсөн', ph, cands, real, grade)
        return Match(cat, reason, ph, cands, real, grade)

    def classify(self, ph):
        # A — регистр
        if ph.reg:
            regs = [r for r in self.by_reg.get(ph.reg, []) if r.id != ph.id]
            if len(regs) == 1:
                r = regs[0]
                name_ok = ph.first == r.first or fuzz.ratio(ph.first, r.first) >= FUZZY_THRESHOLD
                if not name_ok or last_compatible(ph.last, r.last) is False:
                    return Match('C', 'регистр_таарсан_нэр_зөрсөн', ph, regs, r, grade_check(ph, r, self.current_year))
                return self._finish('A', 'регистр', ph, regs, r)
            if len(regs) > 1:
                return Match('C', 'регистр_олон', ph, regs)

        if not ph.first:
            return Match('D', 'нэргүй', ph, [])
        if not ph.school_id:
            return Match('D', 'сургуульгүй', ph, [])

        # B — нэр + овог + сургууль
        same_first = [r for r in self.by_school_first.get((ph.school_id, ph.first), []) if r.id != ph.id]
        exact = [r for r in same_first if last_compatible(ph.last, r.last)]
        if len(exact) == 1:
            r = exact[0]
            # Зөвхөн овгийн эхний үсэг таарсан нь нотолгоо биш (#185 гар шалгалт: 17-оос 9 буруу) — C
            if len(ph.last) == 1 or len(r.last) == 1:
                return self._finish('C', 'овгийн_үсэг', ph, exact, r)
            return self._finish('B', 'нэр_овог_сургууль', ph, exact, r)
        if len(exact) > 1:
            return Match('C', 'олон_нэр_дэвшигч', ph, exact)
        unknown_last = [r for r in same_first if last_compatible(ph.last, r.last) is None]
        if unknown_last:
            return Match('C', 'овог_дутуу', ph, unknown_last,
                         unknown_last[0] if len(unknown_last) == 1 else None)

        # C — fuzzy нэр, ижил сургууль
        fuzzy = []
        firsts = self.school_firsts.get(ph.school_id, ())
        for name, score, _ in process.extract(ph.first, firsts, scorer=fuzz.ratio,
                                              score_cutoff=FUZZY_THRESHOLD, limit=None):
            fuzzy += [r for r in self.by_school_first[(ph.school_id, name)]
                      if r.id != ph.id and last_compatible(ph.last, r.last) is not False]
        if fuzzy:
            return Match('C', 'fuzzy', ph, fuzzy, fuzzy[0] if len(fuzzy) == 1 else None)
        return Match('D', 'олдсонгүй', ph, [])
