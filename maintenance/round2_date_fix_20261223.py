# 2026-12-23: пост №518-ын огноог засаж, аймаг/дүүрэгт залруулга, 286082 сурагчид тодруулга илгээнэ. APPLY=1 үед л хийнэ.
import os

from accounts.models import Province
from django.contrib.auth.models import User
from emails.html import text_email
from posts.models import Post
from schools.moderator import NOTICE_FROM_EMAIL, blocked_emails, norm_email, province_admins

APPLY = os.environ.get('APPLY') == '1'
SIG = '\n\nХүндэтгэсэн,\n\nМатематикийн олимпиадын хороо\n'
OLD = 'II давааны I шат <strong>2027 оны 1 дүгээр сарын 14-нд</strong> болно.</p>'
NEW = ('II давааны I шат <strong>2027 оны 1 дүгээр сарын 14, 15-нд</strong> болно: C ангилал 14-нд, D ангилал 15-нд, '
       'E, F ангилал 14, 15-нд.</p>')
post = Post.objects.get(id=518)
assert post.descr.count(OLD) == 1
if APPLY:
    with open(os.path.expanduser('~/backups/posts/post518_descr_20261223.html'), 'x') as f:
        f.write(post.descr)
    post.descr = post.descr.replace(OLD, NEW)
    post.save(update_fields=['descr', 'updatedate'])
    print('POST OK', NEW in Post.objects.get(id=518).descr, flush=True)


def send(tag, to, subject, body):
    print(tag, to, flush=True)
    if not APPLY:
        return
    try:
        text_email(subject=subject, body=body + SIG, from_email=NOTICE_FROM_EMAIL, to=to,
                   reply_to=[NOTICE_FROM_EMAIL]).send()
        print('  SENT', flush=True)
    except Exception as e:
        print('  ERR', e, flush=True)


body = '''Сайн байна уу,

ММО-63 II давааны I шатны (аймаг, дүүргийн олимпиад) хуваарийг тодруулж байна:

- C (5-6-р анги): 2027 оны 1 дүгээр сарын 14
- D (7-8-р анги): 2027 оны 1 дүгээр сарын 15
- E (9-10-р анги), F (11-12-р анги): 2027 оны 1 дүгээр сарын 14, 15

12 дугаар сарын 2-ны имэйлд бүх ангиллыг 1 дүгээр сарын 14-нд гэж бичсэнийг ийнхүү залруулж байна. Зохион байгуулалтдаа энэ хуваарийг баримтална уу.'''
blocked = blocked_emails()
for p in Province.objects.exclude(contact_person=None).order_by('id'):
    to = sorted({norm_email(u.email) for u in province_admins(p, blocked)})
    if to:
        send(f'{p.id} {p.name}', to, f'Залруулга: ММО-63 II давааны I шатны хуваарь — {p.name}', body)

u = User.objects.get(id=286082)
assert u.data.school_id is None
send('286082', [u.email], 'ММО-63 II даваа: сургуулиа тодруулна уу', f'''Сайн байна уу, {u.first_name},

Таны mmo.mn дахь бүртгэлд (ID {u.id}) сургууль, аймаг/дүүрэг тань заагдаагүй байна. Иймээс та ММО-63 II давааны I шатны (аймаг, дүүргийн олимпиад) F ангиллын оролцогчдын аймаг, дүүрэгт илгээсэн жагсаалтад ороогүй байна.

Дараах мэдээллийг энэ имэйлд хариу болгон аль болох хурдан ирүүлнэ үү:
- Одоо суралцаж буй аймаг/дүүрэг, сургууль, анги
- I даваанд (2026 оны 10 дугаар сард) аль сургууль дээр оролцсон

Мэдээллийг тань сургуультай тань тулгаж шалгасны дараа шийдвэрлэж, танд мэдэгдэнэ.''')
