"""The migration copies only each selected legacy draft and preserves its actual content."""

import os
import subprocess
import sys


def test_populated_legacy_upgrade_and_sqlite_roundtrip(tmp_path):
    script = r'''
import os
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select, inspect
from sqlalchemy.orm import Session
from app.models import initial_schema as old
from app.models import tables as t
cfg = Config('services/api/alembic.ini')
command.upgrade(cfg, '0005_upload_filename')
engine = create_engine(os.environ['DATABASE_URL'])
with Session(engine) as db:
 user = old.User(id='u',email='migration@test.invalid',password_hash='isolated')
 db.add(user); db.flush()
 project = old.Project(owner_id='u',name='原项目',authorized_use_scope='历史授权原值，不能冒充简介')
 db.add(project);db.flush()
 episode = old.Episode(project_id=project.id,episode_no=1)
 db.add(episode);db.flush()
 run = old.AnalysisRun(owner_id='u',episode_id=episode.id,state='ready')
 db.add(run);db.flush()
 original = {'characters':[], 'scenes':[], 'segments':[], 'evidence':[], 'review_issues':[], 'original_test_text':'人工内容原样迁移'}
 current = old.ScriptVersion(episode_id=episode.id,created_by='u',source_run_id=run.id,label='old current',snapshot=original)
 candidate = old.ScriptVersion(episode_id=episode.id,created_by='system',source_run_id=run.id,label='old candidate',snapshot={'candidate':'never activate'})
 db.add_all([current,candidate]);db.flush()
 episode.current_version_id=current.id
 selected_id, episode_id, project_id = current.id,episode.id,project.id
 db.commit()
command.upgrade(cfg,'head')
with Session(engine) as db:
 rows=db.scalars(select(t.CurrentScript)).all()
 assert len(rows)==1 and rows[0].id==selected_id and rows[0].snapshot==original
 assert db.get(t.Episode,episode_id).current_script_id==selected_id
 assert db.get(t.Project,project_id).description==''
 assert db.get(t.Project,project_id).authorized_use_scope=='历史授权原值，不能冒充简介'
 assert len(db.scalars(select(t.ScriptVersion)).all())==2
 assert db.get(t.Project,project_id).updated_at==rows[0].updated_at
checks=inspect(engine).get_check_constraints('episodes')
assert any('episode_no' in c['sqltext'] for c in checks)
command.downgrade(cfg,'base')
command.upgrade(cfg,'head')
print('populated copy, selected-only, historical fields, constraints and empty roundtrip passed')
'''
    env = {**os.environ, "DATABASE_URL": "sqlite:///" + str(tmp_path / "migration.db"), "PYTHONPATH": "services/api"}
    result = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
