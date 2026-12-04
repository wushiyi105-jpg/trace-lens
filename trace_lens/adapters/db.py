import time
import uuid

from sqlalchemy import Boolean, Column, Float, Integer, JSON, String, create_engine, or_, select, update
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.pool import StaticPool

from trace_lens.domain.errors import Conflict, DomainError

Base = declarative_base()


class Record(Base):
    __tablename__ = 'records'
    id = Column(String(100), primary_key=True)
    kind = Column(String(40), nullable=False, index=True)
    title = Column(String(240), nullable=False)
    data = Column(JSON, nullable=False)
    revision = Column(Integer, nullable=False, default=1)
    created = Column(Float, nullable=False)
    updated = Column(Float, nullable=False)


class Revision(Base):
    __tablename__ = 'revisions'
    id = Column(String(150), primary_key=True)
    record_id = Column(String(100), nullable=False, index=True)
    revision = Column(Integer, nullable=False)
    data = Column(JSON, nullable=False)
    title = Column(String(240), nullable=False)


class Task(Base):
    __tablename__ = 'tasks'
    id = Column(String(80), primary_key=True)
    subject_id = Column(String(100), nullable=False)
    subject_revision = Column(Integer, nullable=False)
    goal = Column(String(4000), nullable=False)
    scope = Column(JSON, nullable=False)
    status = Column(String(40), nullable=False)
    checkpoint = Column(JSON, nullable=False)
    fingerprint = Column(String(64), nullable=False)
    owner = Column(String(64), nullable=False, default='')
    lease_until = Column(Float, nullable=False, default=0)
    calls = Column(Integer, nullable=False, default=0)
    attempts = Column(Integer, nullable=False, default=0)
    deadline = Column(Float, nullable=False)
    error = Column(String(3000), nullable=False, default='')
    result_id = Column(String(100), nullable=False, default='')
    created = Column(Float, nullable=False)
    version = Column(Integer, nullable=False, default=0)
    cancelled = Column(Boolean, nullable=False, default=False)


def row(value):
    return {c.name: getattr(value, c.name) for c in value.__table__.columns} if value else None


class SqlStore:
    def __init__(self, url):
        kw = {'connect_args': {'check_same_thread': False, 'timeout': 15}}
        if url == 'sqlite://':
            kw['poolclass'] = StaticPool
        self.engine = create_engine(url, **kw)
        self.sf = sessionmaker(bind=self.engine, expire_on_commit=False)

    def get(self, key):
        with self.sf() as s:
            return row(s.get(Record, key))

    def at(self, key, revision):
        with self.sf() as s:
            v = s.get(Revision, f'{key}:{revision}')
            current = s.get(Record, key)
            return {**row(current), 'data': v.data, 'revision': revision, 'title': v.title} if v and current else None

    def list(self, kind=''):
        with self.sf() as s:
            query = select(Record).order_by(Record.updated.desc())
            if kind:
                query = query.where(Record.kind == kind)
            return [row(x) for x in s.scalars(query)]

    def create(self, kind, title, data, key=''):
        key = key or f'{kind}_{uuid.uuid4().hex[:14]}'
        now = time.time()
        with self.sf.begin() as s:
            existing = s.get(Record, key)
            if existing:
                return row(existing)
            r = Record(id=key, kind=kind, title=title[:240], data=data, revision=1, created=now, updated=now)
            s.add(r)
            s.add(Revision(id=f'{key}:1', record_id=key, revision=1, data=data, title=title[:240]))
        return row(r)

    def update(self, key, revision, data, title=''):
        with self.sf.begin() as s:
            old = s.get(Record, key)
            if not old:
                raise DomainError('记录不存在')
            title = title[:240] if title else old.title
            changed = s.execute(update(Record).where(Record.id == key, Record.revision == revision)
                                .values(data=data, title=title, revision=revision + 1, updated=time.time()))
            if changed.rowcount != 1:
                raise Conflict('版本已变化，输入未覆盖旧记录；请刷新后比较保存')
            s.add(Revision(id=f'{key}:{revision + 1}', record_id=key, revision=revision + 1, data=data, title=title))
        return self.get(key)

    def config(self):
        v = self.get('ai_config')
        return v['data'] if v else {}

    def save_config(self, data):
        v = self.get('ai_config')
        if v:
            self.update(v['id'], v['revision'], data)
        else:
            self.create('config', '模型配置', data, 'ai_config')

    def task(self, key):
        with self.sf() as s:
            return row(s.get(Task, key))

    def tasks(self):
        with self.sf() as s:
            return [row(t) for t in s.scalars(select(Task).order_by(Task.created.desc()))]

    def confirm(self, token, fingerprint):
        with self.sf.begin() as s:
            conf = s.get(Record, token)
            if not conf or conf.kind != 'confirmation':
                raise Conflict('确认凭据不存在')
            d = conf.data
            subject = s.get(Record, d['subject_id'])
            if d['used'] or d['expires'] < time.time() or d['fingerprint'] != fingerprint:
                raise Conflict('确认已使用、过期或模型配置变化，请重新预览')
            if not subject or subject.revision != d['revision']:
                raise Conflict('来源版本变化，请重新预览')
            fresh = {**d, 'used': True}
            changed = s.execute(update(Record).where(Record.id == token, Record.revision == conf.revision)
                                .values(data=fresh, revision=conf.revision + 1))
            if changed.rowcount != 1:
                raise Conflict('确认已被另一请求使用')
            if d.get('task_id'):
                task = s.get(Task, d['task_id'])
                if not task or task.status not in ('needs_confirmation', 'failed', 'paused') or task.cancelled:
                    raise Conflict('任务当前状态不可重新确认')
                if (task.subject_id != d['subject_id'] or task.subject_revision != d['revision']
                    or task.scope != d['scope'] or task.goal != d['goal']):
                    raise Conflict('任务与重新确认的内容不一致')
                task.fingerprint = fingerprint
                task.status = 'queued'
                task.owner = ''
                task.lease_until = 0
                task.error = ''
                task.deadline = time.time() + 600
                return task.id
            key = 'task_' + uuid.uuid4().hex[:14]
            s.add(Task(id=key, subject_id=subject.id, subject_revision=subject.revision,
                       goal=d['goal'], scope=d['scope'], status='queued', checkpoint={}, fingerprint=fingerprint,
                       owner='', lease_until=0, calls=0, attempts=0, deadline=time.time() + 600,
                       error='', result_id='', created=time.time(), version=0, cancelled=False))
            return key

    def acquire(self, key, owner):
        now = time.time()
        with self.sf.begin() as s:
            v = s.execute(update(Task).where(Task.id == key, Task.cancelled.is_(False), Task.attempts < 4,
                         Task.status.in_(('queued', 'failed', 'paused', 'running')),
                         or_(Task.owner == '', Task.lease_until < now))
                         .values(owner=owner, lease_until=now + 120, status='running', error='',
                                 attempts=Task.attempts + 1, version=Task.version + 1))
            return v.rowcount == 1

    def reserve(self, key, owner, budget):
        now = time.time()
        with self.sf.begin() as s:
            v = s.execute(update(Task).where(Task.id == key, Task.owner == owner, Task.status == 'running',
                         Task.cancelled.is_(False), Task.lease_until >= now, Task.deadline > now,
                         Task.calls < budget)
                         .values(calls=Task.calls + 1, lease_until=now + 120, version=Task.version + 1))
            return v.rowcount == 1

    def checkpoint(self, key, owner, data):
        with self.sf.begin() as s:
            v = s.execute(update(Task).where(Task.id == key, Task.owner == owner, Task.status == 'running',
                         Task.cancelled.is_(False), Task.lease_until >= time.time())
                         .values(checkpoint=data, version=Task.version + 1))
            if v.rowcount != 1:
                raise Conflict('执行权已变化，检查点未覆盖当前状态')

    def stop(self, key, owner, status, error):
        with self.sf.begin() as s:
            s.execute(update(Task).where(Task.id == key, Task.owner == owner, Task.cancelled.is_(False))
                      .values(status=status, error=error[:3000], owner='', lease_until=0, version=Task.version + 1))

    def cancel(self, key):
        with self.sf.begin() as s:
            s.execute(update(Task).where(Task.id == key, Task.status.notin_(('done', 'cancelled')))
                      .values(cancelled=True, status='cancelled', owner='', lease_until=0, version=Task.version + 1))

    def resume(self, key):
        now = time.time()
        with self.sf.begin() as s:
            v = s.execute(update(Task).where(Task.id == key, Task.cancelled.is_(False), Task.calls < 8,
                         Task.attempts < 4,
                         or_(Task.status.in_(('failed', 'paused')), (Task.status == 'running') & (Task.lease_until < now)))
                         .values(status='queued', owner='', lease_until=0, deadline=now + 600, error='',
                                 version=Task.version + 1))
            return v.rowcount == 1

    def finish(self, key, owner, result):
        result_id = 'result_' + key
        with self.sf.begin() as s:
            current = s.get(Task, key)
            if current and current.status == 'done':
                return current.result_id
            v = s.execute(update(Task).where(Task.id == key, Task.owner == owner, Task.status == 'running',
                         Task.cancelled.is_(False), Task.lease_until >= time.time())
                         .values(status='done', result_id=result_id, owner='', lease_until=0, version=Task.version + 1))
            if v.rowcount != 1:
                raise Conflict('任务已取消或执行权改变，未保存完成态')
            if not s.get(Record, result_id):
                now = time.time()
                s.add(Record(id=result_id, kind='result', title=result.get('title', current.goal)[:240], data=result,
                             revision=1, created=now, updated=now))
                s.add(Revision(id=result_id + ':1', record_id=result_id, revision=1, data=result,
                               title=result.get('title', current.goal)[:240]))
        return result_id
