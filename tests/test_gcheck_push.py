"""구글 가격을 올릴 때 저장소 폴더의 작업을 건드리지 않는지. 임시 저장소를 만들어 실제로 커밋·푸시해 본다 (네트워크는 쓰지 않음)."""
import subprocess

import pytest

from flightwatch import gcheck


def git(cwd, *args) -> str:
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(cwd, message, files: dict):
    for name, text in files.items():
        (cwd / name).parent.mkdir(parents=True, exist_ok=True)
        (cwd / name).write_text(text, encoding="utf-8")
    git(cwd, "add", "-A")
    git(cwd, "commit", "-q", "-m", message)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """(원격 저장소, PC 의 저장소 폴더). 원격 main 에는 gcheck 가 고치는 세 파일이 올라가 있다."""
    (tmp_path / "gitconfig").write_text("", encoding="utf-8")
    for k, v in {"GIT_CONFIG_GLOBAL": str(tmp_path / "gitconfig"), "GIT_CONFIG_NOSYSTEM": "1",
                 "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                 "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}.items():
        monkeypatch.setenv(k, v)  # 이 컴퓨터의 git 설정(서명 등)에 기대지 않게
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    git(tmp_path, "init", "-q", "-b", "main", str(work))
    commit(work, "처음", {name: "{}\n" for name in gcheck.FILES})
    git(work, "remote", "add", "origin", str(origin))
    git(work, "push", "-q", "-u", "origin", "main")
    monkeypatch.setattr(gcheck, "ROOT", work)
    return origin, work


subjects = lambda where, ref="main": git(where, "log", "--format=%s", ref).splitlines()


def test_push_leaves_the_working_branch_and_its_commits_alone(repo):
    origin, work = repo
    git(work, "checkout", "-q", "-b", "feature")
    commit(work, "작업 중", {"wip.py": "x = 1\n"})                                # 푸시 안 한 커밋
    (work / "state/google.json").write_text('{"고치는 중": 1}\n', encoding="utf-8")  # 커밋 안 한 수정
    (work / "memo.txt").write_text("메모", encoding="utf-8")
    before = git(work, "status", "--porcelain")

    copy = gcheck.main_copy()
    assert (copy / "state/google.json").read_text(encoding="utf-8") == "{}\n"  # 이 폴더가 아니라 main 의 내용을 읽는다
    assert gcheck.publish(lambda: (copy / "state/google.json").write_text('{"k": 1}\n', encoding="utf-8"))

    assert subjects(origin) == ["구글 가격 갱신", "처음"]  # '작업 중' 커밋은 올라가지 않는다
    assert git(origin, "show", "--format=", "--name-only", "main") == "state/google.json"
    assert git(origin, "show", "main:state/google.json") == '{"k": 1}'
    # 저장소 폴더는 그대로: 브랜치, 커밋, 고치던 파일
    assert git(work, "branch", "--show-current") == "feature" and subjects(work, "HEAD") == ["작업 중", "처음"]
    assert git(work, "status", "--porcelain") == before
    assert (work / "state/google.json").read_text(encoding="utf-8") == '{"고치는 중": 1}\n'


def test_push_is_redone_on_top_when_actions_pushed_first(repo, tmp_path):
    origin, work = repo
    actions = tmp_path / "actions"
    git(tmp_path, "clone", "-q", str(origin), str(actions))
    copy, calls = gcheck.main_copy(), []

    def write():
        calls.append(1)
        if len(calls) == 1:  # 우리가 고치는 사이에 Actions 검색이 먼저 올림
            commit(actions, "알림 기록 갱신", {"docs/data/deals.json": '{"deals": []}\n'})
            git(actions, "push", "-q", "origin", "main")
        (copy / "state/google_deals.json").write_text('{"k": 2}\n', encoding="utf-8")
    assert gcheck.publish(write) and len(calls) == 2
    assert subjects(origin) == ["구글 가격 갱신", "알림 기록 갱신", "처음"]
    assert git(origin, "show", "main:docs/data/deals.json") == '{"deals": []}'  # Actions 가 올린 것을 덮어쓰지 않는다

    assert gcheck.publish(lambda: None) and len(subjects(origin)) == 3  # 바뀐 것이 없으면 커밋하지 않는다
