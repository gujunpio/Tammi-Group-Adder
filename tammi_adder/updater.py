"""Online auto-updater backed by GitHub Releases (or custom JSON manifest)."""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import ssl
import subprocess
import sys
import threading
import urllib.error
import urllib.request
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

from tammi_adder import APP_VERSION
from tammi_adder.config import DEFAULT_UPDATE_URL
from tammi_adder.paths import get_logs_dir, get_updates_dir

logger = logging.getLogger(__name__)

_VERSION_NUMS_RE = re.compile(r"\d+")
_GITHUB_REPO_RE = re.compile(
    r"^https?://github\.com/([^/\s]+)/([^/\s]+?)(?:\.git)?(?:/releases(?:/.*)?)?/?$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class UpdateInfo:
    """Result of checking for a newer Tammi Group Adder release."""

    current_version: str
    latest_version: str
    has_update: bool
    release_name: str = ""
    notes: str = ""
    download_url: str = ""
    asset_name: str = ""
    asset_size: int = 0
    html_url: str = ""
    published_at: str = ""
    can_auto_install: bool = False
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def parse_version(raw: str) -> tuple[int, ...]:
    """Parse version/tag string such as 'v1.4.1' or '1.4' into numeric tuple."""
    nums = [int(n) for n in _VERSION_NUMS_RE.findall(str(raw or ""))]
    return tuple(nums) if nums else (0,)


def is_newer_version(latest: str, current: str) -> bool:
    """Return True if ``latest`` is strictly newer than ``current`` (zero-padded)."""
    a = parse_version(latest)
    b = parse_version(current)
    width = max(len(a), len(b))
    a_pad = a + (0,) * (width - len(a))
    b_pad = b + (0,) * (width - len(b))
    return a_pad > b_pad


def normalize_update_url(url: str | None) -> str:
    """Normalize a GitHub repo/releases URL into the GitHub Releases Latest API URL."""
    raw = (url or "").strip()
    if not raw:
        return DEFAULT_UPDATE_URL
    m = _GITHUB_REPO_RE.match(raw)
    if m:
        owner, repo = m.group(1), m.group(2)
        return f"https://api.github.com/repos/{owner}/{repo}/releases/latest"
    return raw


def is_frozen_app() -> bool:
    """Return True when running from the packaged PyInstaller executable."""
    return bool(getattr(sys, "frozen", False))


def get_install_dir() -> Path:
    """Return directory containing TammiAdder.exe (when frozen) or repo root."""
    if is_frozen_app():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def check_install_dir_writable(install_dir: Path | None = None) -> tuple[bool, str]:
    """Verify the application installation folder is writable before downloading."""
    target = install_dir or get_install_dir()
    probe = target / ".tammi_update_write_test"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True, ""
    except OSError as exc:
        return (
            False,
            f"Thư mục cài đặt '{target}' không có quyền ghi ({exc}). "
            "Hãy di chuyển thư mục tool sang ổ D:\\ hoặc Desktop rồi thử lại.",
        )


def _select_zip_asset(assets: list[dict[str, Any]]) -> tuple[str, str, int]:
    """Pick the best TammiAdder .zip asset from a GitHub release's assets list."""
    zips = [
        a
        for a in assets
        if isinstance(a, dict)
        and str(a.get("name") or "").lower().endswith(".zip")
        and str(a.get("browser_download_url") or "").startswith("http")
    ]
    if not zips:
        return "", "", 0

    def _priority(asset: dict[str, Any]) -> tuple[int, int]:
        name = str(asset.get("name") or "").lower()
        is_backup = 1 if ("backup" in name or "tkinter" in name) else 0
        is_tammi = 0 if "tammiadder" in name else 1
        return (is_backup, is_tammi)

    zips.sort(key=_priority)
    chosen = zips[0]
    return (
        str(chosen.get("browser_download_url") or ""),
        str(chosen.get("name") or ""),
        int(chosen.get("size") or 0),
    )


def _clean_notes(text: str, max_chars: int = 800) -> str:
    cleaned = str(text or "").strip()
    if len(cleaned) > max_chars:
        cleaned = cleaned[: max_chars - 1].rstrip() + "…"
    return cleaned


def parse_release_payload(
    payload: dict[str, Any],
    *,
    current_version: str = APP_VERSION,
    frozen: bool | None = None,
) -> UpdateInfo:
    """Parse either a GitHub Releases API JSON or a custom JSON manifest."""
    is_frozen = is_frozen_app() if frozen is None else frozen

    # GitHub Releases API format has tag_name & assets; custom manifest has version & download_url.
    raw_tag = str(payload.get("tag_name") or payload.get("version") or "").strip()
    latest = raw_tag.lstrip("vV").strip()
    release_name = str(payload.get("name") or (f"Phiên bản {latest}" if latest else "")).strip()
    notes = _clean_notes(str(payload.get("body") or payload.get("notes") or ""))
    html_url = str(payload.get("html_url") or payload.get("release_url") or "").strip()
    published_at = str(payload.get("published_at") or "").strip()

    download_url = str(payload.get("download_url") or "").strip()
    asset_name = str(payload.get("asset_name") or "").strip()
    asset_size = int(payload.get("asset_size") or 0)
    if not download_url and isinstance(payload.get("assets"), list):
        download_url, asset_name, asset_size = _select_zip_asset(payload["assets"])

    if not latest:
        return UpdateInfo(
            current_version=current_version,
            latest_version=current_version,
            has_update=False,
            message="Không đọc được số phiên bản từ máy chủ cập nhật.",
        )

    has_update = is_newer_version(latest, current_version)
    can_auto = bool(has_update and is_frozen and download_url)
    if has_update:
        msg = f"Đã có phiên bản mới v{latest} (hiện tại v{current_version})."
    else:
        msg = f"Bạn đang dùng phiên bản mới nhất (v{current_version})."

    return UpdateInfo(
        current_version=current_version,
        latest_version=latest,
        has_update=has_update,
        release_name=release_name,
        notes=notes,
        download_url=download_url,
        asset_name=asset_name,
        asset_size=asset_size,
        html_url=html_url,
        published_at=published_at,
        can_auto_install=can_auto,
        message=msg,
    )


def _build_ssl_context() -> ssl.SSLContext:
    """Build an SSL context trusting both Windows system CAs and bundled certifi roots.

    Some Windows 10 machines lack refreshed Root CA entries for GitHub in the local
    store that Python's OpenSSL reads, causing ``unable to get local issuer certificate``.
    Loading ``certifi.where()`` on top of ``ssl.create_default_context()`` keeps full TLS
    certificate & hostname verification enabled while trusting both standard public CAs
    and corporate/antivirus proxy roots installed in Windows.
    """
    ctx = ssl.create_default_context()
    try:
        import certifi

        cafile = certifi.where()
        if cafile and Path(cafile).is_file():
            ctx.load_verify_locations(cafile=cafile)
    except Exception as exc:
        logger.debug("Không nạp được chứng chỉ gốc certifi bổ sung: %s", exc)
    return ctx


def check_for_update(
    update_url: str | None = None,
    *,
    current_version: str = APP_VERSION,
    timeout: float = 10.0,
) -> UpdateInfo:
    """Query GitHub Releases (or manifest URL) and compare against ``current_version``."""
    endpoint = normalize_update_url(update_url)
    req = urllib.request.Request(
        endpoint,
        headers={
            "User-Agent": f"TammiAdder/{current_version}",
            "Accept": "application/vnd.github+json",
        },
    )
    urlopen_kwargs: dict[str, Any] = {"timeout": timeout}
    if endpoint.lower().startswith("https://"):
        urlopen_kwargs["context"] = _build_ssl_context()
    try:
        with urllib.request.urlopen(req, **urlopen_kwargs) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("Phản hồi máy chủ không đúng định dạng JSON.")
        return parse_release_payload(data, current_version=current_version)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return UpdateInfo(
                current_version=current_version,
                latest_version=current_version,
                has_update=False,
                message=f"Bạn đang dùng phiên bản mới nhất (v{current_version}).",
            )
        if exc.code == 403:
            raise RuntimeError("GitHub đang giới hạn tạm thời lượt kiểm tra cập nhật. Thử lại sau ít phút.") from exc
        raise RuntimeError(f"Máy chủ cập nhật trả về lỗi HTTP {exc.code}.") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Không thể kết nối máy chủ cập nhật (kiểm tra mạng Internet): {exc.reason}") from exc
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"Không thể kiểm tra cập nhật: {exc}") from exc


def _locate_exe_root(extract_dir: Path, exe_name: str = "TammiAdder.exe") -> Path | None:
    """Locate the directory inside an extracted update zip that contains ``TammiAdder.exe``."""
    if (extract_dir / exe_name).is_file():
        return extract_dir
    for child in extract_dir.iterdir():
        if child.is_dir() and (child / exe_name).is_file():
            return child
    return None


def download_and_stage_update(
    info: UpdateInfo,
    *,
    updates_dir: Path | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
    timeout: float = 30.0,
) -> tuple[Path, Path]:
    """Download the update zip, verify integrity, extract, and return ``(staging_root, zip_path)``."""
    if not info.download_url:
        raise RuntimeError("Bản phát hành mới chưa đính kèm file cài đặt (.zip).")

    base_dir = updates_dir or get_updates_dir()
    base_dir.mkdir(parents=True, exist_ok=True)
    safe_ver = re.sub(r"[^0-9A-Za-z._-]", "_", info.latest_version or "latest")
    zip_path = base_dir / f"TammiAdder_v{safe_ver}.zip"
    part_path = base_dir / f"TammiAdder_v{safe_ver}.zip.part"
    extract_dir = base_dir / f"staging_v{safe_ver}"

    req = urllib.request.Request(
        info.download_url,
        headers={"User-Agent": f"TammiAdder/{info.current_version}"},
    )
    downloaded = 0
    total = info.asset_size

    urlopen_kwargs: dict[str, Any] = {"timeout": timeout}
    if info.download_url.lower().startswith("https://"):
        urlopen_kwargs["context"] = _build_ssl_context()

    try:
        with urllib.request.urlopen(req, **urlopen_kwargs) as resp:
            hdr_len = resp.headers.get("Content-Length")
            if hdr_len and hdr_len.isdigit():
                total = int(hdr_len)
            with open(part_path, "wb") as fp:
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise RuntimeError("Đã hủy tải bản cập nhật.")
                    chunk = resp.read(64 * 1024)
                    if not chunk:
                        break
                    fp.write(chunk)
                    downloaded += len(chunk)
                    if progress_cb is not None:
                        progress_cb(downloaded, total, "downloading")
        part_path.replace(zip_path)
    except Exception:
        part_path.unlink(missing_ok=True)
        raise

    if progress_cb is not None:
        progress_cb(downloaded, total or downloaded, "extracting")

    if extract_dir.exists():
        shutil.rmtree(extract_dir, ignore_errors=True)
    extract_dir.mkdir(parents=True, exist_ok=True)

    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            bad = zf.testzip()
            if bad is not None:
                raise RuntimeError(f"File cập nhật bị hỏng ({bad}). Vui lòng thử tải lại.")
            zf.extractall(extract_dir)
    except zipfile.BadZipFile as exc:
        zip_path.unlink(missing_ok=True)
        shutil.rmtree(extract_dir, ignore_errors=True)
        raise RuntimeError("File cập nhật tải về không phải định dạng ZIP hợp lệ.") from exc

    exe_root = _locate_exe_root(extract_dir)
    if exe_root is None:
        shutil.rmtree(extract_dir, ignore_errors=True)
        raise RuntimeError("Gói cập nhật không chứa file TammiAdder.exe hợp lệ.")

    return exe_root, zip_path


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _find_powershell_exe() -> str:
    """Resolve full path to Windows PowerShell 5.1, falling back to PATH."""
    sys_root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    candidate = sys_root / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if candidate.is_file():
        return str(candidate)
    return "powershell.exe"


def launch_windows_updater(
    staging_root: Path,
    install_dir: Path,
    *,
    zip_path: Path | None = None,
    exe_name: str = "TammiAdder.exe",
    current_pid: int | None = None,
    updates_dir: Path | None = None,
    logs_dir: Path | None = None,
    relaunch: bool = True,
) -> Path:
    """Spawn a hidden PowerShell updater script that swaps files after exit and restarts app."""
    pid = current_pid if current_pid is not None else os.getpid()
    u_dir = updates_dir or get_updates_dir()
    u_dir.mkdir(parents=True, exist_ok=True)
    log_file = (logs_dir or get_logs_dir()) / "updater.log"
    log_file.parent.mkdir(parents=True, exist_ok=True)
    script_path = u_dir / "apply_update.ps1"

    zip_arg = str(zip_path) if zip_path is not None else ""
    relaunch_flag = "$true" if relaunch else "$false"
    script_body = f"""$ErrorActionPreference = 'Stop'
$targetPid = {pid}
$stagingDir = {_ps_quote(str(staging_root.resolve()))}
$installDir = {_ps_quote(str(install_dir.resolve()))}
$exeName = {_ps_quote(exe_name)}
$zipFile = {_ps_quote(zip_arg)}
$logFile = {_ps_quote(str(log_file.resolve()))}
$shouldRelaunch = {relaunch_flag}

function Write-Log([string]$msg) {{
    $ts = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
    Add-Content -Path $logFile -Value "$ts $msg" -Encoding UTF8 -ErrorAction SilentlyContinue
}}

function Invoke-WithRetry([scriptblock]$Action, [string]$Label, [int]$Retries = 15, [int]$DelayMs = 500) {{
    for ($attempt = 1; $attempt -le $Retries; $attempt++) {{
        try {{
            & $Action
            return
        }} catch {{
            if ($attempt -ge $Retries) {{ throw }}
            Write-Log "Thu lai $Label (lan $attempt/$Retries): $($_.Exception.Message)"
            Start-Sleep -Milliseconds $DelayMs
        }}
    }}
}}

Write-Log "Bat dau cap nhat vao $installDir (cho PID $targetPid thoat)"
for ($i = 0; $i -lt 120; $i++) {{
    if (-not (Get-Process -Id $targetPid -ErrorAction SilentlyContinue)) {{ break }}
    Start-Sleep -Milliseconds 250
}}
Start-Sleep -Milliseconds 800

$oldInternal = Join-Path $installDir '_internal'
$bakInternal = Join-Path $installDir '_internal_old_bak'
$newInternal = Join-Path $stagingDir '_internal'

try {{
    if (Test-Path $bakInternal) {{
        Invoke-WithRetry -Label "xoa _internal_old_bak cu" -Action {{
            Remove-Item -Path $bakInternal -Recurse -Force
        }}
    }}
    if ((Test-Path $oldInternal) -and (Test-Path $newInternal)) {{
        Invoke-WithRetry -Label "doi ten _internal cu" -Action {{
            Move-Item -Path $oldInternal -Destination $bakInternal -Force
        }}
    }}

    Get-ChildItem -Path $stagingDir -Force | ForEach-Object {{
        $item = $_
        $dest = Join-Path $installDir $item.Name
        Invoke-WithRetry -Label ("sao chep " + $item.Name) -Action {{
            if ($item.PSIsContainer) {{
                Copy-Item -Path $item.FullName -Destination $dest -Recurse -Force
            }} else {{
                Copy-Item -Path $item.FullName -Destination $dest -Force
            }}
        }}
    }}

    if (Test-Path $bakInternal) {{
        Remove-Item -Path $bakInternal -Recurse -Force -ErrorAction SilentlyContinue
    }}
    Write-Log "Sao chep ban moi thanh cong."
}} catch {{
    Write-Log "LOI khi cap nhat: $($_.Exception.Message)"
    if ((Test-Path $bakInternal) -and -not (Test-Path $oldInternal)) {{
        Move-Item -Path $bakInternal -Destination $oldInternal -Force -ErrorAction SilentlyContinue
        Write-Log "Da khoi phuc thu muc _internal cu."
    }}
    exit 1
}}

Remove-Item -Path $stagingDir -Recurse -Force -ErrorAction SilentlyContinue
if ($zipFile -and (Test-Path $zipFile)) {{
    Remove-Item -Path $zipFile -Force -ErrorAction SilentlyContinue
}}

if ($shouldRelaunch) {{
    $exePath = Join-Path $installDir $exeName
    if (Test-Path $exePath) {{
        Write-Log "Khoi dong lai $exePath"
        try {{
            Start-Process -FilePath $exePath -WorkingDirectory $installDir
        }} catch {{
            Write-Log "LOI khoi dong lai ung dung: $($_.Exception.Message)"
        }}
    }} else {{
        Write-Log "Khong tim thay $exePath de khoi dong lai."
    }}
}}
"""
    script_path.write_text(script_body, encoding="utf-8-sig")

    if sys.platform == "win32":
        # Note: Do NOT combine DETACHED_PROCESS with PowerShell on Windows —
        # powershell.exe exits immediately with code 0 without executing -File
        # when launched with DETACHED_PROCESS. CREATE_NO_WINDOW + CREATE_NEW_PROCESS_GROUP
        # keeps the script hidden and independent from the exiting parent app.
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
        subprocess.Popen(
            [
                _find_powershell_exe(),
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-WindowStyle",
                "Hidden",
                "-File",
                str(script_path),
            ],
            creationflags=creation_flags,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
    return script_path
