"""
fairplay.py — Шударга оролцооны (answer-similarity) статистик шинжилгээ.

Хуучин cheating_analysis.py / cheating_analysis_pro.py-г орлох арга зүй:

1. Сургууль бүрийн БҮХ сурагчийг (зөвхөн топ-10 биш) хос хосоор нь харьцуулна.
2. Хос бүрийн бодлого тус бүр дээр «бие даан бодсон бол ижил хариулт гарах
   магадлал»-ыг улсын өгөгдлөөс тооцно:
       P(ижил) = [P(хоёулаа зөв) + P(хоёулаа буруу)·C] / P(хоёулаа бичсэн)
   - Зөвхөн хоёулаа хариулт бичсэн бодлогыг харьцуулна (хоосон-хоосон
     давхцал нотолгоо биш).
   - Зөв/хоосон байх магадлал нь сурагчийн «бусад бодлогын оноо»-оос
     (rest score) хамаарна — сайн сурагчид зөв хариултаараа давхцах нь
     хэвийн гэдгийг тооцно.
   - C = хоёр сурагч ИЖИЛ БУРУУ тоо бичих магадлал. Улсын хэмжээнд олон
     хүүхэд бичсэн «түгээмэл буруу хариулт» (жишээ нь 100) давхцах нь сул
     нотолгоо, ховор буруу тоо давхцах нь хүчтэй нотолгоо болно. Түвшний
     (онооны бүлгийн) хамаарлыг мөн тооцно.
3. Ажиглагдсан ижил хариултын тоонд Poisson-binomial (Generalized Binomial
   Test) сүүлийн магадлал p-г тооцно. p маш бага бол хос «сэжигтэй».
4. Босгыг өөр аймгийн, хэзээ ч хуулж чадахгүй санамсаргүй хосуудаар
   (null хос) шалгаж, хуурамч дохионы түвшинг эмпирикээр баталгаажуулна.
5. Сэжигтэй хосуудаас граф байгуулж холбоост бүлэг (cluster)-ийг олно.
6. Сургуулийн хэмжээнд: хэвийн бус давхцал (ХБД) = хосуудын дунджаар хүлээгдэхээс
   хэдэн хувиар илүү ижил хариулттай байгаа нь — багшийн хариулт өгсөн,
   нийтээрээ хуулсан зэрэг сургууль даяарх хэв маягийг илрүүлнэ.

Анхаар: энэ бол статистик дохио, хуулсны нотолгоо биш. Нэг багшаас ижил
арга заалгасан, хариултын хуудсыг буруу оруулсан, давхар бүртгэл зэрэг
шалтгаанаар ч дохио гарч болно.
"""

from collections import defaultdict
import math

import numpy as np

BLANK = np.int64(-(2 ** 62))      # хоосон хариултын тэмдэглэгээ

# Хосын босго (нэг хосын хувьд, засваргүй p-value)
PAIR_ALPHA = 1e-6        # «сэжигтэй»
PAIR_ALPHA_STRONG = 1e-9  # «хүчтэй»
N_BANDS = 4               # буруу хариултын тархалтын онооны бүлэг
WRONG_PRIOR = 30.0        # бүлгийн тархалтыг улсын тархалт руу татах жин
MIN_SCHOOL = 5            # сургуулийн шинжилгээнд орох доод сурагч
EA_MIN_N = 10             # EA-аар эрсдэл тогтоох доод сурагч


# ----------------------------------------------------------------------
# Өгөгдөл ачаалах
# ----------------------------------------------------------------------

def load_olympiad(olympiad_id):
    """Олимпиадын хариултыг матриц хэлбэрээр ачаална.

    Returns dict:
        A  (N,K) int64 хариулт, хоосон = BLANK
        C  (N,K) bool зөв эсэх (Result.score > 0)
        users: list of user_id, school: np.array school_id (0 = байхгүй)
        info: user_id -> {name, school_id}
    """
    from olympiad.models import Result, Problem, ScoreSheet

    orders = list(Problem.objects.filter(olympiad_id=olympiad_id)
                  .order_by('order').values_list('order', flat=True))
    col = {o: k for k, o in enumerate(orders)}
    K = len(orders)

    sheets = list(ScoreSheet.objects.filter(olympiad_id=olympiad_id)
                  .order_by('user_id', 'id')  # тогтвортой дараалал → давтагдах үр дүн
                  .values_list('user_id', 'school_id', 'total', 'is_official',
                               'user__last_name', 'user__first_name'))
    row = {}
    users, schools, totals, official, names = [], [], [], [], []
    for uid, sid, tot, off, ln, fn in sheets:
        if uid in row:
            continue
        row[uid] = len(users)
        users.append(uid)
        schools.append(sid or 0)
        totals.append(tot or 0)
        official.append(bool(off))
        names.append(f"{ln or ''} {fn or ''}".strip())

    N = len(users)
    A = np.full((N, K), BLANK, dtype=np.int64)
    C = np.zeros((N, K), dtype=bool)
    for uid, order, ans, score in (Result.objects.filter(olympiad_id=olympiad_id)
                                   .values_list('contestant_id', 'problem__order',
                                                'answer', 'score').iterator(chunk_size=20000)):
        i = row.get(uid)
        k = col.get(order)
        if i is None or k is None:
            continue
        if ans is not None:
            A[i, k] = ans
        C[i, k] = bool(score and score > 0)

    return {
        'olympiad_id': olympiad_id, 'K': K, 'A': A, 'C': C,
        'users': np.array(users, dtype=np.int64),
        'school': np.array(schools, dtype=np.int64),
        'total': np.array(totals, dtype=float),
        'official': np.array(official, dtype=bool),
        'names': names,
    }


# ----------------------------------------------------------------------
# Улсын загвар (бие даасан хариултын магадлал)
# ----------------------------------------------------------------------

class NullModel:
    """Сурагч бүрийн бодлого тус бүр дээрх хоосон/зөв/буруу магадлал ба
    буруу хариултуудын давхцах магадлалыг улсын өгөгдлөөс тооцно."""

    def __init__(self, A, C):
        N, K = A.shape
        self.K = K
        blank = A == BLANK
        wrong = ~blank & ~C
        S = C.sum(1)
        rest = S[:, None] - C                       # (N,K) rest score 0..K-1

        # P(blank | rest), P(correct | rest) — Лапласын тэгшитгэлтэй
        pb = np.zeros((K, K))
        pc = np.zeros((K, K))
        for q in range(K):
            r = rest[:, q]
            n_r = np.bincount(r, minlength=K).astype(float)
            b_r = np.bincount(r, weights=blank[:, q], minlength=K)
            c_r = np.bincount(r, weights=C[:, q], minlength=K)
            # rest score-оор жигдрүүлэлт: хөрш бүлгүүдийг бага жингээр нэмнэ
            pb[q] = (b_r + 1.0 * blank[:, q].mean()) / (n_r + 1.0)
            pc[q] = (c_r + 1.0 * C[:, q].mean()) / (n_r + 1.0)
        self.pb, self.pc = pb, pc
        self.rest = rest

        # Онооны бүлэг (буруу хариултын тархалтад)
        qs = np.quantile(S, np.linspace(0, 1, N_BANDS + 1)[1:-1])
        self.band_edges = qs
        band = np.searchsorted(qs, S, side='right')
        band = np.minimum(band, N_BANDS - 1)
        self.band = band

        # CB[q, b1, b2] = Σ_w f_q,b1(w) f_q,b2(w)
        CB = np.zeros((K, N_BANDS, N_BANDS))
        self.wrong_freq = []                        # тайланд: түгээмэл буруу
        for q in range(K):
            wmask = wrong[:, q]
            vals = A[wmask, q]
            bands = band[wmask]
            uniq, inv = np.unique(vals, return_inverse=True)
            nat = np.bincount(inv, minlength=len(uniq)).astype(float)
            nat_f = nat / max(nat.sum(), 1)
            self.wrong_freq.append(dict(zip(uniq.tolist(), nat_f.tolist())))
            F = np.zeros((N_BANDS, len(uniq)))
            for b in range(N_BANDS):
                cnt = np.bincount(inv[bands == b], minlength=len(uniq)).astype(float)
                F[b] = (cnt + WRONG_PRIOR * nat_f) / (cnt.sum() + WRONG_PRIOR)
            CB[q] = F @ F.T
        self.CB = CB

    def category_probs(self, idx):
        """Сонгосон сурагчдын (n,K) хоосон, зөв, буруу магадлал + бүлэг."""
        K = self.K
        r = self.rest[idx]                          # (n,K)
        qi = np.broadcast_to(np.arange(K), r.shape)
        b = self.pb[qi, r]
        c = self.pc[qi, r]
        # нийлбэр 1-ээс хэтрэхгүй байх
        s = b + c
        over = s > 0.999
        if over.any():
            b = np.where(over, b / s * 0.999, b)
            c = np.where(over, c / s * 0.999, c)
        w = 1.0 - b - c
        return b, c, w, self.band[idx]


# ----------------------------------------------------------------------
# Хосын тест
# ----------------------------------------------------------------------

def poisson_binomial_sf(P, obs):
    """P: (M,K) item match probabilities, obs: (M,) observed matches.
    Returns P(X >= obs) for each row (exact DP)."""
    M, K = P.shape
    dist = np.zeros((M, K + 1))
    dist[:, 0] = 1.0
    for k in range(K):
        p = P[:, k:k + 1]
        new = dist * (1 - p)
        new[:, 1:] += dist[:, :-1] * p
        dist = new
    cum = np.cumsum(dist[:, ::-1], axis=1)[:, ::-1]  # cum[:, m] = P(X>=m)
    res = cum[np.arange(M), obs]
    return np.clip(res, 1e-300, 1.0)


def pair_stats(model, A, C, ia, ib):
    """Хосуудын (ia[m], ib[m]) статистик.

    Returns dict of arrays: match, wrong_match, expected, var, p
    """
    b1, c1, w1, g1 = model.category_probs(ia)
    b2, c2, w2, g2 = model.category_probs(ib)
    K = model.K
    qi = np.arange(K)[None, :]
    coll = model.CB[qi, g1[:, None], g2[:, None]]
    Aa, Ab = A[ia], A[ib]
    # Зөвхөн хоёулаа хариулт бичсэн бодлогуудыг харьцуулна: хоосон үлдээх
    # зан нь хүн бүрт өөр тул хоосон-хоосон давхцлыг нотолгоо гэж үзэхгүй.
    both = (Aa != BLANK) & (Ab != BLANK)
    P = (c1 * c2 + w1 * w2 * coll) / np.maximum((1 - b1) * (1 - b2), 1e-9)
    P = np.where(both, np.clip(P, 1e-9, 1 - 1e-9), 0.0)

    same = (Aa == Ab) & both
    wrong_same = same & ~C[ia]
    obs = same.sum(1)
    return {
        'match': obs,
        'wrong_match': wrong_same.sum(1),
        'expected': P.sum(1),
        'var': (P * (1 - P)).sum(1),
        'p': poisson_binomial_sf(P, obs),
        'common': both.sum(1),
    }


def _components(n, edges):
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for a, b in edges:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
    groups = defaultdict(list)
    for v in {x for e in edges for x in e}:
        groups[find(v)].append(v)
    return sorted(groups.values(), key=len, reverse=True)


# ----------------------------------------------------------------------
# Олимпиадын шинжилгээ
# ----------------------------------------------------------------------

def analyze(olympiad_id, null_pairs=300000, seed=63):
    """Нэг олимпиадын бүрэн шинжилгээ.

    Returns dict:
        data, model, schools (list of dict), pairs (list of flagged pair dict),
        calibration (dict), hist (within/null -log10 p histograms)
    """
    from schools.models import School

    D = load_olympiad(olympiad_id)
    A, C = D['A'], D['C']
    N, K = A.shape
    model = NullModel(A, C)
    S = C.sum(1)

    school_meta = {s.id: s for s in School.objects.filter(
        id__in=set(D['school'].tolist()) - {0}).select_related('province', 'province__zone')}

    # --- null хос: өөр аймгийн сурагчид --------------------------------
    rng = np.random.default_rng(seed)
    prov_of_school = {sid: (s.province_id or 0) for sid, s in school_meta.items()}
    prov = np.array([prov_of_school.get(s, 0) for s in D['school']])
    ia = rng.integers(0, N, null_pairs)
    ib = rng.integers(0, N, null_pairs)
    ok = (prov[ia] != prov[ib]) & (prov[ia] > 0) & (prov[ib] > 0)
    ns = pair_stats(model, A, C, ia[ok], ib[ok])
    null_logp = -np.log10(ns['p'])

    # --- сургууль бүр ---------------------------------------------------
    by_school = defaultdict(list)
    for i, s in enumerate(D['school']):
        if s:
            by_school[int(s)].append(i)

    nat_mean = float(S.mean())
    schools, flagged_pairs = [], []
    within_logp = []
    total_pairs = 0
    for sid, idx in by_school.items():
        meta = school_meta.get(sid)
        n = len(idx)
        rec = {
            'olympiad_id': olympiad_id, 'school_id': sid,
            'school_name': meta.name if meta else f'#{sid}',
            'province_id': meta.province_id if meta else 0,
            'province_name': meta.province.name if meta and meta.province else 'Тодорхойгүй',
            'zone_id': (meta.province.zone_id if meta and meta.province else 0) or 0,
            'n': n, 'mean': float(S[idx].mean()), 'analyzed': n >= MIN_SCHOOL,
            'flag_pairs': 0, 'strong_pairs': 0, 'flag_students': 0,
            'max_cluster': 0, 'ea': 0.0, 'dup_sheets': 0, 'pairs': n * (n - 1) // 2,
        }
        if n >= 2:
            idx = np.array(idx)
            ti, tj = np.triu_indices(n, 1)
            st = pair_stats(model, A, C, idx[ti], idx[tj])
            total_pairs += len(ti)
            lp = -np.log10(st['p'])
            within_logp.append(lp)
            rec['ea'] = float(((st['match'] - st['expected']) / K).mean())
            flag = st['p'] < PAIR_ALPHA
            strong = st['p'] < PAIR_ALPHA_STRONG
            dup = (st['match'] == K) & (st['wrong_match'] >= 2)
            rec['flag_pairs'] = int(flag.sum())
            rec['strong_pairs'] = int(strong.sum())
            rec['dup_sheets'] = int(dup.sum())
            edges = [(int(ti[m]), int(tj[m])) for m in np.nonzero(flag)[0]]
            comps = _components(n, edges)
            rec['flag_students'] = len({x for e in edges for x in e})
            rec['max_cluster'] = len(comps[0]) if comps else 0
            cl_of = {}
            for c_no, comp in enumerate(comps, 1):
                for v in comp:
                    cl_of[v] = c_no
            rec['clusters'] = [[int(D['users'][idx[v]]) for v in comp] for comp in comps]
            for m in np.nonzero(flag)[0]:
                a, b = int(idx[ti[m]]), int(idx[tj[m]])
                flagged_pairs.append({
                    'olympiad_id': olympiad_id, 'school_id': sid,
                    'u1': int(D['users'][a]), 'u2': int(D['users'][b]),
                    'n1': D['names'][a], 'n2': D['names'][b],
                    's1': int(S[a]), 's2': int(S[b]),
                    'match': int(st['match'][m]), 'wrong_match': int(st['wrong_match'][m]),
                    'expected': float(st['expected'][m]), 'logp': float(lp[m]),
                    'cluster': cl_of.get(int(ti[m]), 0),
                    'dup': bool(dup[m]),
                    'same_name': _same_name(D['names'][a], D['names'][b]),
                    'ans1': A[a].tolist(), 'ans2': A[b].tolist(),
                    'cor1': C[a].tolist(), 'cor2': C[b].tolist(),
                })
        rec['flag_share'] = rec['flag_students'] / n if n else 0.0
        rec['risk'] = risk_level(rec)
        schools.append(rec)

    within_logp = np.concatenate(within_logp) if within_logp else np.array([])
    bins = np.arange(0, 16.5, 0.5)
    calib = {
        'null_pairs': int(ok.sum()),
        'null_flag': int((ns['p'] < PAIR_ALPHA).sum()),
        'null_strong': int((ns['p'] < PAIR_ALPHA_STRONG).sum()),
        'null_rate': float((ns['p'] < PAIR_ALPHA).mean()),
        'within_pairs': int(total_pairs),
        'within_flag': int((within_logp > -math.log10(PAIR_ALPHA)).sum()),
        'expected_false': float(total_pairs * max((ns['p'] < PAIR_ALPHA).mean(), PAIR_ALPHA)),
        'null_mean_excess': float(((ns['match'] - ns['expected']) / K).mean()),
    }
    hist = {
        'bins': bins.tolist(),
        'within': np.histogram(np.minimum(within_logp, 15.99), bins)[0].tolist(),
        'null': np.histogram(np.minimum(null_logp, 15.99), bins)[0].tolist(),
    }
    return {
        'olympiad_id': olympiad_id, 'N': N, 'K': K, 'nat_mean': nat_mean,
        'model': model, 'data': D, 'schools': schools, 'pairs': flagged_pairs,
        'calibration': calib, 'hist': hist,
    }


def _same_name(a, b):
    a, b = a.lower().split(), b.lower().split()
    return bool(a and b and a[-1] == b[-1])  # нэр (first_name) ижил


def risk_level(rec):
    """Сургуулийн эрсдлийн түвшин: 0 ногоон, 1 шар, 2 улбар, 3 улаан."""
    if not rec['analyzed']:
        return -1
    fs, mc, sp, ea = rec['flag_students'], rec['max_cluster'], rec['strong_pairs'], rec['ea']
    share = rec['flag_share']
    # EA нь цөөн сурагчтай сургуульд хэт хэлбэлзэлтэй тул зөвхөн >= EA_MIN_N үед
    if rec['n'] < EA_MIN_N:
        ea = 0.0
    if (mc >= 5 and share >= 0.2) or (sp >= 3 and share >= 0.3) or ea >= 0.25:
        return 3
    if mc >= 3 or sp >= 1 or (fs >= 4 and share >= 0.15) or ea >= 0.15:
        return 2
    if fs >= 2 or ea >= 0.08:
        return 1
    return 0
