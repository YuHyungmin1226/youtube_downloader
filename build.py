#!/usr/bin/env python3
"""
YouTube 다운로더 빌드 스크립트

Windows: release/ 에 설치 파일(YouTube_Downloader-Setup-<버전>.exe) + 설치 없이 실행하는 폴더(YouTube_Downloader/)
         + 포터블 zip(YouTube_Downloader-<버전>-portable-win-x64.zip)을 만든다 (release_kit.py).
macOS/Linux: PyInstaller 로 실행 파일(.app 번들)을 만들어 release/ 에 두고 배포용 ZIP 을 만든다.
"""

import os
import platform
import sys
import shutil
import subprocess
import zipfile
from datetime import datetime
from pathlib import Path

import release_kit

APP_NAME = "YouTube_Downloader"
SYSTEM_NAME = platform.system()
VERSION = datetime.now().strftime("%Y.%m.%d")
ROOT = Path(__file__).resolve().parent

# 불필요한 대용량 Qt 모듈을 제외하여 빌드 속도 및 용량 최적화
EXCLUDED_QT_MODULES = [
    "PySide6.Qt3DAnimation",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DRender",
    "PySide6.QtAsyncio",
    "PySide6.QtBluetooth",
    "PySide6.QtCharts",
    "PySide6.QtConcurrent",
    "PySide6.QtDataVisualization",
    "PySide6.QtDesigner",
    "PySide6.QtGraphs",
    "PySide6.QtGraphsWidgets",
    "PySide6.QtHelp",
    "PySide6.QtHttpServer",
    "PySide6.QtLocation",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtNetworkAuth",
    "PySide6.QtNfc",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtPositioning",
    "PySide6.QtPrintSupport",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuick3D",
    "PySide6.QtQuickControls2",
    "PySide6.QtQuickTest",
    "PySide6.QtQuickWidgets",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtSensors",
    "PySide6.QtSerialBus",
    "PySide6.QtSerialPort",
    "PySide6.QtSpatialAudio",
    "PySide6.QtSql",
    "PySide6.QtStateMachine",
    "PySide6.QtSvg",
    "PySide6.QtSvgWidgets",
    "PySide6.QtTest",
    "PySide6.QtTextToSpeech",
    "PySide6.QtUiTools",
    "PySide6.QtWebChannel",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebSockets",
    "PySide6.QtWebView",
    "PySide6.QtXml",
]


def ensure_icon():
    """icon.png로부터 icon.ico 생성 (Windows 실행 파일 아이콘용)"""
    icon_png = ROOT / "icon.png"
    icon_ico = ROOT / "icon.ico"
    if not icon_png.exists():
        return
    if not icon_ico.exists() or icon_png.stat().st_mtime > icon_ico.stat().st_mtime:
        try:
            from PIL import Image
            img = Image.open(icon_png)
            img.save(
                icon_ico,
                format="ICO",
                sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
            )
            print("[INFO] icon.ico 생성 완료")
        except Exception as e:
            print(f"[WARN] icon.ico 생성 건너뜀: {e}")


def clean_build_dirs():
    """빌드 디렉토리 및 임시 파일 정리"""
    dirs_to_clean = ["build", "dist", "__pycache__"]
    for dir_name in dirs_to_clean:
        p = ROOT / dir_name
        if p.exists():
            print(f"[INFO] {dir_name} 디렉토리 삭제 중...")
            shutil.rmtree(p, ignore_errors=True)

    for spec_file in ROOT.glob("*.spec"):
        print(f"[INFO] {spec_file.name} 스펙 파일 삭제 중...")
        try:
            spec_file.unlink()
        except OSError:
            pass


def check_build_dependencies():
    """빌드 전 필수 패키지 확인 (yt-dlp-ejs가 없으면 exe가 실행 중 GitHub 접속에 의존하게 됨)"""
    missing = []
    for module in ("PyInstaller", "PySide6", "yt_dlp", "yt_dlp_ejs", "imageio_ffmpeg"):
        try:
            __import__(module)
        except ImportError:
            missing.append(module)
    if missing:
        print(f"[ERROR] 빌드에 필요한 패키지가 없습니다: {', '.join(missing)}")
        print("        python -m pip install -r requirements-build.txt 를 먼저 실행하세요.")
        return False
    return True


def common_pyinstaller_args():
    """모든 OS 공통 PyInstaller 옵션 (경로는 절대 경로)"""
    args = [
        release_kit.add_data(ROOT / "icon.png", "."),
        "--collect-all=yt_dlp",
        "--collect-all=yt_dlp_ejs",
        "--collect-all=imageio_ffmpeg",
        "--hidden-import=PySide6.QtCore",
        "--hidden-import=PySide6.QtWidgets",
        "--hidden-import=PySide6.QtGui",
        "--hidden-import=truststore",
        "--hidden-import=requests",
        "--hidden-import=urllib.request",
        "--hidden-import=urllib.parse",
    ]

    # QuickJS 런타임 번들 추가
    qjs_bin = ROOT / ("bin/qjs.exe" if SYSTEM_NAME == "Windows" else "bin/qjs")
    if qjs_bin.exists():
        args.append(f"--add-binary={qjs_bin}{os.pathsep}bin")

    # 불필요한 Qt 서브모듈 제외
    args += [f"--exclude-module={mod}" for mod in EXCLUDED_QT_MODULES]
    return args


def _prepare_windows_build():
    """Windows 빌드 전 점검: 필수 패키지 확인, 아이콘 생성"""
    if not check_build_dependencies():
        raise release_kit.BuildError("빌드에 필요한 패키지가 없습니다.")
    ensure_icon()


# Windows: 설치 파일 + 실행 폴더 + 포터블 zip
WINDOWS_APP = release_kit.App(
    root=ROOT,
    name=APP_NAME,
    display_name="YouTube Downloader",
    version=VERSION,
    entry="youtube_downloader.py",
    app_id="D916B7F3-C4D1-4984-B224-EB586AEFE541",
    icon="icon.ico",
    windowed=True,
    pyinstaller_args=common_pyinstaller_args(),
    extra_files=["README.md"],
    pre_build=_prepare_windows_build,
    uninstall_delete=[r"{localappdata}\YouTubeDownloader\google_login"],  # 로그인 정보(전용 브라우저 프로필)
    # 시스템 기본 DLL 우선 탐색 (다른 Python 배포판의 DLL 이 섞이지 않게)
    env_prepend_path=[
        str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"),
        os.environ.get("SystemRoot", r"C:\Windows"),
    ],
)


def build_executable():
    """PyInstaller를 사용하여 실행 파일 빌드 (macOS/Linux)"""
    print("=" * 60)
    print("YouTube 다운로더 빌드 시작 (PyInstaller)")
    print("=" * 60)

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--windowed",
        f"--name={APP_NAME}",
        "--clean",
        "--noconfirm",
        # macOS: --onedir 번들, Linux: --onefile
        "--onedir" if SYSTEM_NAME == "Darwin" else "--onefile",
        *common_pyinstaller_args(),
    ]

    # 아이콘 설정
    if SYSTEM_NAME == "Darwin" and (ROOT / "icon.icns").exists():
        cmd.append(f"--icon={ROOT / 'icon.icns'}")

    cmd.append(str(ROOT / "youtube_downloader.py"))

    print("실행 명령어:", " ".join(cmd))
    try:
        subprocess.run(cmd, check=True, cwd=ROOT)
        print("[SUCCESS] PyInstaller 빌드 성공!")
        return True
    except subprocess.CalledProcessError as e:
        print(f"[ERROR] 빌드 실패: {e}")
        return False


def get_build_artifact():
    """빌드 결과물 경로 반환 (macOS/Linux)"""
    if SYSTEM_NAME == "Darwin":
        app_bundle = Path("dist") / f"{APP_NAME}.app"
        artifact = app_bundle if app_bundle.exists() else Path("dist") / APP_NAME
    else:
        artifact = Path("dist") / APP_NAME
    return artifact if artifact.exists() else None


def copy_to_release():
    """빌드된 결과물을 release 폴더에 복사"""
    artifact = get_build_artifact()
    if not artifact:
        print("[ERROR] 빌드 산출물을 찾을 수 없습니다.")
        return None

    release_dir = Path("release")
    release_dir.mkdir(exist_ok=True)

    release_artifact = release_dir / artifact.name

    print(f"[INFO] release 디렉토리로 복사 중: {release_artifact}")
    if artifact.is_dir():  # macOS .app 번들
        if release_artifact.exists():
            shutil.rmtree(release_artifact)
        shutil.copytree(str(artifact), str(release_artifact), symlinks=True)
    else:
        # 임시 이름으로 복사한 뒤 한 번에 교체 → 실패해도 기존 릴리스는 그대로 남음
        tmp = release_artifact.with_name(release_artifact.name + ".new")
        try:
            shutil.copy2(str(artifact), str(tmp))
            os.replace(tmp, release_artifact)
        except OSError as e:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            print(f"[ERROR] {release_artifact.name} 교체 실패: {e}")
            print("        실행 중인 YouTube_Downloader를 종료한 후 다시 빌드하세요.")
            return None

    size_mb = release_artifact.stat().st_size / (1024 * 1024)
    print(f"[SUCCESS] 실행 파일 복사 완료 (크기: {size_mb:.1f} MB)")
    return release_artifact


def create_zip_package(release_artifact):
    """배포용 ZIP 압축 파일 생성 (macOS/Linux)"""
    platform_label = {
        "Windows": "Windows",
        "Darwin": "macOS",
        "Linux": "Linux",
    }.get(SYSTEM_NAME, SYSTEM_NAME or "Unknown")

    zip_path = Path("release") / f"{APP_NAME}_v{VERSION}_{platform_label}.zip"
    print(f"[INFO] 배포용 ZIP 압축 생성 중: {zip_path}")

    try:
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
            if release_artifact.is_dir():
                for p in release_artifact.rglob("*"):
                    zipf.write(p, p.relative_to(release_artifact.parent))
            else:
                zipf.write(release_artifact, release_artifact.name)

            # 사용자 배포용: 실행 파일 + 안내 문서만 (QuickJS·FFmpeg는 실행 파일 안에 포함됨)
            readme = Path("README.md")
            if readme.exists():
                zipf.write(readme, readme.name)

        zip_size_mb = zip_path.stat().st_size / (1024 * 1024)
        print(f"[SUCCESS] 배포 ZIP 패키지 생성 완료: {zip_path} ({zip_size_mb:.1f} MB)")
        return zip_path
    except Exception as e:
        print(f"[ERROR] ZIP 패키지 생성 실패: {e}")
        try:
            zip_path.unlink(missing_ok=True)  # 쓰다 만 ZIP 정리
        except OSError:
            pass
        return None


def prune_release_dir(keep):
    """release 폴더에는 최종 결과물만 남김 (이전 이름의 실행 파일, 예전 날짜의 ZIP 정리)"""
    keep = {Path(k).resolve() for k in keep if k}
    for item in Path("release").iterdir():
        if item.resolve() in keep or item.suffix.lower() not in (".exe", ".zip", ".app"):
            continue
        try:
            if item.is_dir():
                shutil.rmtree(item)
            else:
                item.unlink()
            print(f"[INFO] 이전 릴리스 파일 정리: {item.name}")
        except OSError as e:
            print(f"[WARN] {item.name} 정리 실패: {e}")


def main():
    os.chdir(ROOT)
    if SYSTEM_NAME == "Windows":
        return release_kit.build_windows_release(WINDOWS_APP)

    if not check_build_dependencies():
        return False
    clean_build_dirs()

    try:
        if not build_executable():
            return False

        artifact = copy_to_release()
        if not artifact:
            return False

        zip_pkg = create_zip_package(artifact)
        if not zip_pkg:
            return False  # 예전 ZIP은 지우지 않음
        prune_release_dir([artifact, zip_pkg])
    finally:
        # 성공/실패와 관계없이 build/, dist/, .spec 등 중간 산출물 정리
        clean_build_dirs()

    print("=" * 60)
    print("모든 빌드 프로세스가 정상적으로 완료되었습니다.")
    print(f"- 실행 파일: {artifact}")
    if zip_pkg:
        print(f"- 배포 압축: {zip_pkg}")
    print("=" * 60)
    return True


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
