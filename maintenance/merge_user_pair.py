"""
Давхар хоёр бүртгэлийг нэгтгэнэ (DUP → PRIMARY). Имэйл мэдэгдэл ИЛГЭЭХГҮЙ.

accounts.views.admin._perform_merge-ийн оронд хэрэглэнэ: үндсэн бүртгэлийг
тодорхой заана, EnrollmentLog-ийг шилжүүлнэ, талбарыг зөвхөн SET-ээр
өгсөн утгаар солино, мэдэгдэл явуулахгүй.

Анхдагчаар dry-run: бүх өөрчлөлтийг transaction дотор хийгээд буцаана.

  PRIMARY=158387 DUP=314373 python manage.py shell < maintenance/merge_user_pair.py
  PRIMARY=97368 DUP=200951 SET='{"grade": "12-р анги"}' python manage.py shell < maintenance/merge_user_pair.py
  ... APPLY=1 ...   # бодитоор нэгтгэх (нөөц ~/backups/user_merge/-д)

SET: UserMeta талбар (reg_num, mobile, gender, grade, level, school, province;
FK талбарыг нэр эсвэл id-аар) болон User талбар (email, last_name, first_name).
"""
import json
import os
from datetime import datetime
from pathlib import Path

from django.apps import apps
from django.contrib.auth.models import User
from django.core import serializers
from django.db import transaction

from accounts.models import Grade, Level, Province, UserMergeRequest
from olympiad.management.commands.generate_scoresheets import Command as GenCmd
from olympiad.models import Award, Comment, Result, ScoreSheet
from schools.models import EnrollmentLog, School

PRIMARY = int(os.environ['PRIMARY'])
DUP = int(os.environ['DUP'])
APPLY = os.environ.get('APPLY') == '1'
SET = json.loads(os.environ.get('SET') or '{}')

USER_FIELDS = {'email', 'last_name', 'first_name'}
META_FK = {'grade': Grade, 'level': Level, 'school': School, 'province': Province}


class DryRun(Exception):
    pass


def describe(u):
    m = u.data
    return {
        'id': u.id, 'username': u.username, 'email': u.email,
        'name': f'{u.last_name} {u.first_name}',
        'school': str(m.school) if m.school else None, 'grade': str(m.grade) if m.grade else None,
        'level': str(m.level) if m.level else None, 'province': str(m.province) if m.province else None,
        'gender': m.gender, 'mobile': m.mobile, 'reg_num': m.reg_num,
        'groups': sorted(u.groups.values_list('id', flat=True)),
        'scoresheets': sorted(ScoreSheet.objects.filter(user=u).values_list('olympiad_id', 'total', 'prizes')),
        'results': Result.objects.filter(contestant=u).count(),
        'awards': sorted(Award.objects.filter(contestant=u).values_list('olympiad_id', 'place')),
        'enrollment_logs': EnrollmentLog.objects.filter(user=u).count(),
    }


def resolve_fk(model, value):
    if isinstance(value, int) or str(value).isdigit():
        return model.objects.get(pk=int(value))
    return model.objects.get(name=value)


primary = User.objects.select_related('data').get(pk=PRIMARY)
dup = User.objects.select_related('data').get(pk=DUP)
assert primary.id != dup.id

print('=== ӨМНӨ ===')
print('PRIMARY', json.dumps(describe(primary), ensure_ascii=False, default=str))
print('DUP    ', json.dumps(describe(dup), ensure_ascii=False, default=str))

# Зөрчил: нэг олимпиадад хоёулаа ScoreSheet/Result-тэй бол зогсоно
ss_overlap = set(ScoreSheet.objects.filter(user=primary).values_list('olympiad_id', flat=True)) & \
    set(ScoreSheet.objects.filter(user=dup).values_list('olympiad_id', flat=True))
res_overlap = set(Result.objects.filter(contestant=primary).values_list('olympiad_id', 'problem_id')) & \
    set(Result.objects.filter(contestant=dup).values_list('olympiad_id', 'problem_id'))
if ss_overlap or res_overlap:
    raise SystemExit(f'ЗӨРЧИЛ: ScoreSheet {sorted(ss_overlap)}, Result {sorted(res_overlap)[:10]} — зогслоо')

olympiad_ids = sorted(
    set(ScoreSheet.objects.filter(user__in=[primary, dup]).values_list('olympiad_id', flat=True))
    | set(Result.objects.filter(contestant__in=[primary, dup]).values_list('olympiad_id', flat=True))
)

backup = None
if APPLY:
    bdir = Path.home() / 'backups' / 'user_merge'
    bdir.mkdir(parents=True, exist_ok=True)
    backup = bdir / f'merge_{DUP}_into_{PRIMARY}_{datetime.now():%Y%m%d_%H%M%S}.json'
    objs = [primary, primary.data, dup, dup.data]
    objs += list(ScoreSheet.objects.filter(user__in=[primary, dup]))
    objs += list(Result.objects.filter(contestant__in=[primary, dup]))
    objs += list(Award.objects.filter(contestant__in=[primary, dup]))
    objs += list(EnrollmentLog.objects.filter(user__in=[primary, dup]))
    backup.write_text(json.dumps({
        'primary': PRIMARY, 'dup': DUP, 'set': SET,
        'primary_groups': list(primary.groups.values_list('id', flat=True)),
        'dup_groups': list(dup.groups.values_list('id', flat=True)),
        'objects': json.loads(serializers.serialize('json', objs)),
    }, ensure_ascii=False, indent=1))

moved = {}
try:
    with transaction.atomic():
        meta = primary.data
        for field, value in SET.items():
            if field in USER_FIELDS:
                setattr(primary, field, value)
            elif field in META_FK:
                setattr(meta, field, resolve_fk(META_FK[field], value))
            else:
                setattr(meta, field, value)
        primary.save()
        meta.save()

        primary.groups.add(*dup.groups.all())
        moved['Result'] = Result.objects.filter(contestant=dup).update(contestant=primary)
        moved['Award'] = Award.objects.filter(contestant=dup).update(contestant=primary)
        moved['ScoreSheet'] = ScoreSheet.objects.filter(user=dup).update(user=primary)
        moved['Comment'] = Comment.objects.filter(author=dup).update(author=primary)
        moved['EnrollmentLog'] = EnrollmentLog.objects.filter(user=dup).update(user=primary)
        moved['School.user'] = School.objects.filter(user=dup).update(user=primary)
        moved['School.manager'] = School.objects.filter(manager=dup).update(manager=primary)
        moved['UserMergeRequest'] = UserMergeRequest.objects.filter(requesting_user=dup).update(requesting_user=primary)
        # Имэйлийн түүх: (campaign, user) unique тул primary-д тухайн кампанит
        # ажлын мөр байхгүй үед л шилжүүлнэ; давхардсан мөр dup устахад user=NULL болно.
        EmailRecipient = apps.get_model('emails', 'EmailRecipient')
        primary_campaigns = EmailRecipient.objects.filter(user=primary).values_list('campaign_id', flat=True)
        moved['EmailRecipient'] = EmailRecipient.objects.filter(user=dup).exclude(
            campaign_id__in=list(primary_campaigns)).update(user=primary)
        moved['EmailRecipient (давхар, user=NULL болно)'] = EmailRecipient.objects.filter(user=dup).count()
        dup.delete()

        primary.refresh_from_db()
        primary.data.refresh_from_db()
        print('\n=== ДАРАА ===')
        print('Шилжүүлсэн:', moved)
        print('PRIMARY', json.dumps(describe(primary), ensure_ascii=False, default=str))
        print('DUP устсан:', not User.objects.filter(pk=DUP).exists())
        if not APPLY:
            raise DryRun
except DryRun:
    print('\nDRY-RUN: бүх өөрчлөлтийг буцаалаа. Бодитоор хийхдээ APPLY=1.')
else:
    cmd = GenCmd()
    for oid in olympiad_ids:
        cmd.clear_olympiad_cache(oid)
    print(f'\nНЭГТГЭЛЭЭ. Нөөц: {backup}. Кэш цэвэрлэсэн олимпиад: {olympiad_ids}')
