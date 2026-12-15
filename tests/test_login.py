"""로그인 기능 테스트 (네트워크 · 실제 계정 없이 실행)

    python -m pytest tests
"""
import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import youtube_downloader as app  # noqa: E402

AGE = ("ERROR: [youtube] Tq92D6wQ1mg: Sign in to confirm your age. This video may be inappropriate for some users. "
       "Use --cookies-from-browser or --cookies for the authentication.")


def cookie(name, value="v", domain=".youtube.com", **kw):
    return {"name": name, "value": value, "domain": domain, "path": "/", "secure": True, "expires": 2e9, **kw}


SIGNED_IN = [cookie("LOGIN_INFO"), cookie("SAPISID"), cookie("YSC", session=True, expires=-1)]


# ---------------------------------------------------------------- 오류 판별
@pytest.mark.parametrize("message, need", [
    (AGE, "age"),
    ("ERROR: [youtube] abcdefghijk: Sign in to confirm you’re not a bot. Use --cookies", "bot"),
    ("ERROR: [youtube] abcdefghijk: Private video. Sign in if you've been granted access to this video", "private"),
    ("ERROR: [youtube] abcdefghijk: Join this channel to get access to members-only content", "members"),
    ("ERROR: [youtube:tab] WL: Login details are needed to download this content.", "login"),
    ("ERROR: [youtube] abcdefghijk: Video unavailable", ""),
    ("ERROR: unable to download video data: HTTP Error 403: Forbidden", ""),
    ("ERROR: [vimeo] 123: Use --cookies-from-browser for the authentication", ""),
])
def test_login_need(message, need):
    assert app.login_need(message) == need


def test_messages_depend_on_login_state():
    assert "로그인하면" in app.friendly_error(AGE)
    assert "성인 인증되었는지" in app.friendly_error(AGE, used_login=True)
    assert "YouTube만" in app.friendly_error("ERROR: [vimeo] 1: Use --cookies-from-browser for the authentication")


# ---------------------------------------------------------------- 쿠키 변환
def test_only_youtube_cookies_are_kept():
    text = app.LoginSession._to_netscape(
        SIGNED_IN + [cookie("SID", "secret", ".google.com"), cookie("X", "evil", ".notyoutube.com")])
    assert "google.com" not in text and "evil" not in text
    assert "\t0\tYSC\t" in text  # 세션 쿠키


def test_not_signed_in_gives_nothing():
    assert app.LoginSession._to_netscape([cookie("YSC"), cookie("SAPISID")]) == ""


def test_malformed_cookie_is_dropped():
    assert "bad" not in app.LoginSession._to_netscape(SIGNED_IN + [cookie("bad", "a\tb")])


def test_ytdlp_accepts_cookies_from_memory():
    import io
    text = app.LoginSession._to_netscape(SIGNED_IN)
    with app.youtube_dl.YoutubeDL({"quiet": True, "cookiefile": io.StringIO(text)}) as ydl:
        assert {c.name for c in ydl.cookiejar} == {"LOGIN_INFO", "SAPISID", "YSC"}
        assert ydl.get_info_extractor("Youtube").is_authenticated
        assert not ydl.cookiejar.get_cookie_header("https://example.com/")


# ---------------------------------------------------------------- 세션
@pytest.fixture
def session(tmp_path, monkeypatch):
    s = app.LoginSession(tmp_path / "login")
    monkeypatch.setattr(app.LoginSession, "supported", staticmethod(lambda: True))
    monkeypatch.setattr(app.LoginSession, "find_browsers", staticmethod(lambda: [("chrome", "Chrome", "chrome.exe")]))
    return s


def mark_logged_in(session):
    session.root.mkdir(parents=True, exist_ok=True)
    session._set_marker("chrome")


def test_cookies_cached_and_refreshed(session, monkeypatch):
    reads = []
    monkeypatch.setattr(session, "_read_cookies", lambda *a: reads.append(a) or SIGNED_IN)
    assert session.cookies() is None and not reads  # 로그인 전에는 브라우저를 열지 않음
    mark_logged_in(session)
    assert session.cookies() == session.cookies()
    assert len(reads) == 1
    session.cookies(force=True)
    assert len(reads) == 2


def test_expired_login(session, monkeypatch):
    mark_logged_in(session)
    monkeypatch.setattr(session, "_read_cookies", lambda *a: [cookie("YSC")])
    with pytest.raises(app.LoginError, match="만료"):
        session.cookies()
    assert not session.is_logged_in()


def test_no_cookie_written_to_disk(session, monkeypatch):
    mark_logged_in(session)
    monkeypatch.setattr(session, "_read_cookies", lambda *a: [cookie("LOGIN_INFO", "TOPSECRET"), cookie("SAPISID")])
    assert "TOPSECRET" in session.cookies()
    files = [p for p in session.root.rglob("*") if p.is_file()]
    assert [p.name for p in files] == ["login.json"]
    assert json.loads(files[0].read_text()) == {"browser": "chrome"}


def test_logout_removes_everything(session):
    mark_logged_in(session)
    (session.root / "chrome").mkdir()
    (session.root / "chrome" / "Cookies").write_text("x")
    session.logout()
    assert not session.root.exists() and not session.is_logged_in()


def test_login_flow(session, monkeypatch):
    class Proc:
        pid = 1

    monkeypatch.setattr(app.subprocess, "Popen", lambda *a, **k: Proc())
    monkeypatch.setattr(session, "_wait_window", lambda *a: None)
    monkeypatch.setattr(session, "_read_cookies", lambda *a: [cookie("YSC")])
    with pytest.raises(app.LoginError, match="확인되지 않았습니다"):
        session.login()
    assert not session.is_logged_in()
    monkeypatch.setattr(session, "_read_cookies", lambda *a: SIGNED_IN)
    session.login()
    assert session.is_logged_in()
    cancelled = threading.Event()
    cancelled.set()
    with pytest.raises(app._LoginCancelled):
        session.login(cancelled=cancelled)
    assert session.is_logged_in()  # 다시 로그인을 취소해도 기존 로그인은 유지


@pytest.mark.skipif(not app.LoginSession.find_browsers(), reason="Chrome/Edge 없음")
def test_real_browser_pipe(tmp_path):
    """실제 브라우저를 빈 프로필로 열어 파이프 통신과 정상 종료 확인 (인터넷 접속 없음)"""
    s = app.LoginSession(tmp_path / "login")
    key, _, exe = s.find_browsers()[0]
    s.root.mkdir(parents=True)
    started = time.monotonic()
    assert isinstance(s._read_cookies(key, exe), list)
    assert time.monotonic() - started < s.READ_TIMEOUT
    s.logout()
    assert not s.root.exists()


# ---------------------------------------------------------------- 다운로드 엔진
class FakeLogin:
    def __init__(self, text="COOKIES", error=None):
        self.text, self.error, self.calls = text, error, []

    def is_logged_in(self):
        return bool(self.text or self.error)

    def cookies(self, force=False, status=None, cancel_check=None):
        self.calls.append(force)
        if self.error:
            raise app.LoginError(self.error)
        return self.text


class FakeYdl:
    """runs: 실행마다 호출할 함수 목록. 실행별 옵션은 opts에 기록"""
    runs, opts = [], []

    def __init__(self, opts):
        self.params = opts
        FakeYdl.opts.append(opts)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def download(self, urls):
        FakeYdl.runs[len(FakeYdl.opts) - 1](self.params)


@pytest.fixture
def engine(monkeypatch, tmp_path):
    def start(url, runs, login, **kw):
        FakeYdl.runs, FakeYdl.opts = runs, []
        monkeypatch.setattr(app.youtube_dl, "YoutubeDL", FakeYdl)
        monkeypatch.setattr(app, "LOGIN", login)
        monkeypatch.setattr(app.Config, "get_download_path", lambda self: tmp_path)
        monkeypatch.setattr(app.YouTubeDownloader, "get_ffmpeg_path", lambda self: "ffmpeg")
        monkeypatch.setattr(app.YouTubeDownloader, "get_js_runtime_path", lambda self: "qjs")
        d = app.YouTubeDownloader(url, **kw)
        return d, d.download()
    return start


VIDEO = "https://www.youtube.com/watch?v=Tq92D6wQ1mg"
LIST = "https://www.youtube.com/playlist?list=PLxxxx"


def fail(message):
    def run(opts):
        opts["logger"].error(message)
        if not opts["ignoreerrors"]:
            raise app.DownloadError(message)
    return run


def save(name="a.mp4"):
    return lambda opts: opts["post_hooks"][0](name)


def test_video_uses_account_only_when_needed(engine):
    login = FakeLogin()
    d, ok = engine(VIDEO, [save()], login)
    assert ok and not login.calls and "cookiefile" not in FakeYdl.opts[0]


def test_age_restricted_video_retries_with_login(engine):
    d, ok = engine(VIDEO, [fail(AGE), save()], FakeLogin())
    assert ok and d.used_login and d.login_needed == 0
    assert "cookiefile" not in FakeYdl.opts[0]
    assert FakeYdl.opts[1]["cookiefile"].read() == "COOKIES"


def test_not_logged_in_reports_login_needed(engine):
    d, ok = engine(VIDEO, [fail(AGE)], FakeLogin(text=None))
    assert not ok and d.login_needed == 1 and "로그인하면" in d.error_message


def test_account_not_age_verified_stops(engine):
    d, ok = engine(VIDEO, [fail(AGE), fail(AGE)], FakeLogin())
    assert not ok and "성인 인증되었는지" in d.error_message


def test_rotated_cookies_are_reread_once(engine):
    def rotated(opts):
        opts["logger"].warning("[youtube] The provided YouTube account cookies are no longer valid.")
        fail(AGE)(opts)
    login = FakeLogin()
    d, ok = engine(VIDEO, [fail(AGE), rotated, save()], login)
    assert ok and login.calls == [False, True]
    d, ok = engine(VIDEO, [fail(AGE), rotated, rotated], FakeLogin())
    assert not ok and len(FakeYdl.opts) == 3


def test_expired_login_message(engine):
    d, ok = engine(VIDEO, [fail(AGE)], FakeLogin(error="로그인이 만료되었습니다."))
    assert not ok and d.error_message == "로그인이 만료되었습니다."


def test_preview_hint_starts_with_login(engine):
    d, ok = engine(VIDEO, [save()], FakeLogin(), use_login=True)
    assert ok and "cookiefile" in FakeYdl.opts[0]


def test_other_sites_never_get_the_account(engine):
    login = FakeLogin()
    d, ok = engine("https://vimeo.com/123", [fail("ERROR: [vimeo] 123: Use --cookies-from-browser")], login,
                   use_login=True)
    assert not ok and not login.calls and d.login_needed == 0 and "YouTube만" in d.error_message


def test_playlist_retries_only_login_items(engine):
    def first(opts):
        save("ok.mp4")(opts)
        opts["logger"].error(AGE)
        opts["logger"].error("ERROR: [youtube] deleted0000: Video unavailable")

    def second(opts):
        accept = opts["match_filter"]
        assert accept({"id": "jNQXAC9IVRw"}, incomplete=True) == app._SKIP_OTHERS
        assert accept({"id": "PLxxxx", "_type": "playlist"}, incomplete=True) is None
        assert accept({"id": "Tq92D6wQ1mg"}, incomplete=True) is None
        save("age.mp4")(opts)

    d, ok = engine(LIST, [first, second], FakeLogin())
    assert ok and d.completed_files == ["ok.mp4", "age.mp4"]
    assert d.failed_count == 1 and d.login_needed == 0  # 삭제된 영상만 실패로 남음


def test_private_playlist_is_retried_whole(engine):
    d, ok = engine(LIST, [fail("ERROR: [youtube:tab] PLxxxx: YouTube said: The playlist does not exist."), save()],
                   FakeLogin())
    assert ok and d._only_ids is None and d.failed_count == 0


def test_login_not_suggested_again_when_account_already_tried(engine):
    members = fail("ERROR: [youtube] Tq92D6wQ1mg: Join this channel to get access to members-only content")

    def first(opts):
        save("ok.mp4")(opts)
        members(opts)

    d, ok = engine(LIST, [first, members], FakeLogin())
    assert ok and d.failed_count == 1 and d.login_needed == 0


@pytest.mark.parametrize("path", ["www.youtube.com/clip/abc", "music.youtube.com/browse/MPREb_x",
                                  "www.youtube.com/watch?v=Tq92D6wQ1mg"])
def test_youtube_is_always_https(path):
    assert app.classify_url("http://" + path)[1].startswith("https://")


# ---------------------------------------------------------------- 로그인 창 수명
def test_cancel_before_window_appears(session, monkeypatch):
    class Proc:
        pid = 1
        closed = False

        def poll(self):
            return 0 if self.closed else None

    proc, polls = Proc(), []

    def handles(pid):
        polls.append(1)
        return [1] if len(polls) > 3 else []

    monkeypatch.setattr(app._BrowserWindows, "handles", staticmethod(handles))
    monkeypatch.setattr(app._BrowserWindows, "request_close", staticmethod(lambda pid: setattr(proc, "closed", True)))
    cancelled = threading.Event()
    cancelled.set()
    started = time.monotonic()
    session._wait_window(proc, cancelled, threading.Event())
    assert proc.closed and time.monotonic() - started < 3


def test_cancel_while_checking_leaves_nothing(session, monkeypatch):
    cancelled = threading.Event()
    monkeypatch.setattr(app.subprocess, "Popen", lambda *a, **k: None)
    monkeypatch.setattr(session, "_wait_window", lambda *a: None)
    monkeypatch.setattr(session, "_read_cookies", lambda *a: cancelled.set() or SIGNED_IN)
    with pytest.raises(app._LoginCancelled):
        session.login(cancelled=cancelled)
    assert not session.is_logged_in() and not session.has_data()


# ---------------------------------------------------------------- 화면
@pytest.fixture(scope="module")
def qapp():
    return app.QApplication.instance() or app.QApplication([])


def pump(qapp, until, timeout=5):
    end = time.monotonic() + timeout
    while not until() and time.monotonic() < end:
        qapp.processEvents()
        time.sleep(0.01)
    assert until()


def test_dialog_cancel_waits_for_browser(qapp, session, monkeypatch):
    monkeypatch.setattr(app, "LOGIN", session)
    closed = threading.Event()

    def login(status, cancelled, finish):
        cancelled.wait(5)
        closed.set()
        raise app._LoginCancelled()

    monkeypatch.setattr(session, "login", login)
    dialog = app.LoginDialog()
    dialog.show()
    dialog.on_login()
    assert dialog.login_btn.text() == "로그인 마침"
    dialog.reject()
    assert dialog.isVisible()
    pump(qapp, lambda: not dialog.isVisible())
    assert closed.is_set() and not dialog.changed


def test_leftover_profile_can_be_deleted(qapp, session, monkeypatch):
    monkeypatch.setattr(app, "LOGIN", session)
    assert app.LoginDialog().logout_btn.isHidden()
    (session.root / "chrome").mkdir(parents=True)
    dialog = app.LoginDialog()
    assert not dialog.logout_btn.isHidden()
    dialog.on_logout()
    pump(qapp, lambda: not dialog._busy)
    assert not session.has_data() and dialog.logout_btn.isHidden()


def test_window_offers_login_when_needed(qapp, session, monkeypatch):
    monkeypatch.setattr(app, "LOGIN", session)
    win = app.YouTubeDownloaderWindow()
    win.on_info_failed(win.info_seq, "성인 인증이 필요합니다", True)
    assert not win.preview_login_btn.isHidden()
    win.on_info_failed(win.info_seq, "영상을 찾을 수 없습니다", False)
    assert win.preview_login_btn.isHidden()
    win.on_download_finished({"ok": False, "error": "x", "login_needed": 1})
    assert not win.result_login_btn.isHidden()
    assert win.login_btn.text() == "로그인"
    mark_logged_in(session)
    win.update_controls()
    assert win.login_btn.text() == "로그인됨"
    win.close()
