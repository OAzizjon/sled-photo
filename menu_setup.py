"""Windows 11 menu. Only the explicit, interactive certificate operation requests UAC."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import win32api
import win32con
import win32event
import win32file
import win32process
from win32com.shell import shell,shellcon

BASE = Path(__file__).resolve().parent
MODERN = BASE/'modern'
CERT = MODERN/'SledPhoto.cer'
CERT_HASH = '9695d33a15f98b4a6b568b02eea6030360e067bafc7c3187d6682a9a6ba662b2'
THUMB = 'F35E3998086CDA3336813D268C1FA86DFE69B9FB'
MSIX_HASH = '8851649bc7924094f772fcd3b325c3f003d04b21b75dadfd0050bb76399b7157'
OWNED = MODERN/'installed-cert.txt'
SYSTEM = Path(win32api.GetSystemDirectory())
POWERSHELL = SYSTEM/'WindowsPowerShell/v1.0/powershell.exe'
TITLE = 'След · Основное меню Windows 11'

HEADER = r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new()
$root=(Get-Location).Path
$msix=Join-Path $root 'modern\SledPhoto.msix'
$thumb='F35E3998086CDA3336813D268C1FA86DFE69B9FB'
$machine='Cert:\LocalMachine\TrustedPeople\'+$thumb
$user='Cert:\CurrentUser\TrustedPeople\'+$thumb
$installed=Get-AppxPackage -Name 'SledPhoto.Menu' | Where-Object { $_.Publisher -eq 'CN=SledPhoto Local Explorer' }
"""
CHECK = r"""
if ($installed -and $installed.Status -eq 'Ok') { 'ready' }
elseif ($installed) { throw 'Package already installed but unavailable.' }
elseif ((Get-AuthenticodeSignature -LiteralPath $msix).SignerCertificate.Thumbprint -ne $thumb) { throw 'MSIX signer mismatch.' }
elseif (Test-Path -LiteralPath $machine) { 'trusted' }
else { 'untrusted' }
"""
TRUST = r"""
if (Test-Path -LiteralPath $machine) { 'trusted' } else { 'untrusted' }
"""
ADD = r"""
if (-not (Test-Path -LiteralPath $machine)) { throw '0x800B0109' }
if ((Get-AuthenticodeSignature -LiteralPath $msix).SignerCertificate.Thumbprint -ne $thumb) { throw 'MSIX signer mismatch.' }
Add-AppxPackage -Path $msix -ExternalLocation $root -ErrorAction Stop
$verified=Get-AppxPackage -Name 'SledPhoto.Menu' | Where-Object { $_.Publisher -eq 'CN=SledPhoto Local Explorer' -and $_.Status -eq 'Ok' }
if (-not $verified) { throw 'Could not confirm package status.' }
'ready'
"""
REMOVE = r"""
if ($installed) { Remove-AppxPackage -Package $installed.PackageFullName -ErrorAction Stop }
if (Test-Path -LiteralPath $user) { Remove-Item -LiteralPath $user -ErrorAction Stop }
'removed'
"""


def verify():
    expected=json.loads((MODERN/'integrity.json').read_text(encoding='utf-8'))
    if expected.get('modern/SledPhoto.cer')!=CERT_HASH or expected.get('modern/SledPhoto.msix')!=MSIX_HASH:
        raise ValueError('Не совпадает сертификат или пакет приложения.')
    for name in ['Sled.exe','SledCommand.dll','modern/SledPhoto.msix','modern/SledPhoto.cer']:
        if hashlib.sha256((BASE/name).read_bytes()).hexdigest()!=expected[name]:
            raise ValueError('Повреждён файл '+name)


def describe_error(err):
    if '0x800b0109' in err.lower():
        return '0x800B0109. Windows отклонила подпись MSIX. Проверьте наличие сертификата SledPhoto Local Explorer в TrustedPeople локального компьютера.'
    if 'UnauthorizedAccessException' in err or '0x80070005' in err.lower() or 'Отказано в доступе' in err:
        return '0x80070005. Windows не разрешила доступ к пакетам приложений. Откройте Menu.cmd в Проводнике в обычном профиле Windows.'
    code=re.search(r'0x[0-9A-Fa-f]{8}',err)
    first=err.strip().splitlines()[0] if err.strip() else 'Служба пакетов Windows не ответила.'
    return ((code[0]+' · ') if code and code[0] not in first else '')+first[:300]


def run_ps(body):
    p=subprocess.run([str(POWERSHELL),'-NoLogo','-NoProfile','-NonInteractive','-Command',HEADER+body],
                     capture_output=True,cwd=BASE,creationflags=subprocess.CREATE_NO_WINDOW,timeout=100)
    if p.returncode:
        raise RuntimeError(describe_error(p.stderr.decode('utf-8','replace')))
    return p.stdout.decode('utf-8','replace').strip()


def _certutil(args):
    # Use the OS certificate utility directly. No user scripts or Python with admin rights.
    try:
        proc=shell.ShellExecuteEx(fMask=shellcon.SEE_MASK_NOCLOSEPROCESS,lpVerb='runas',
            lpFile=str(SYSTEM/'certutil.exe'),lpDirectory=str(SYSTEM),
            lpParameters=subprocess.list2cmdline(args),nShow=win32con.SW_HIDE)['hProcess']
    except Exception as exc:
        if getattr(exc,'winerror',None)==1223:
            raise RuntimeError('Запрос Windows отменён. Доверие к сертификату не изменилось.') from exc
        raise
    try:
        if win32event.WaitForSingleObject(proc,120000)!=win32event.WAIT_OBJECT_0:
            raise RuntimeError('Windows не подтвердила изменение сертификата за две минуты. Повторите проверку.')
        code=win32process.GetExitCodeProcess(proc)
        if code:
            raise RuntimeError(f'Ошибка службы сертификатов Windows 0x{code & 0xffffffff:08X}.')
    finally:
        proc.Close()


def add_certificate():
    # Keep the checked file read-locked until the OS has finished importing it.
    handle=win32file.CreateFile(str(CERT),win32con.GENERIC_READ,win32con.FILE_SHARE_READ,
                                None,win32con.OPEN_EXISTING,win32con.FILE_ATTRIBUTE_NORMAL,None)
    try:
        raw=win32file.ReadFile(handle,16384)[1]
        if len(raw)!=win32file.GetFileSize(handle) or hashlib.sha256(raw).hexdigest()!=CERT_HASH:
            raise ValueError('Отпечаток сертификата не совпадает. Установка отменена.')
        _certutil(['-addstore','TrustedPeople',str(CERT)])
    finally:
        handle.Close()
    OWNED.write_text(THUMB,encoding='ascii')
    if run_ps(TRUST)!='trusted':
        raise RuntimeError('Windows не подтвердила добавление сертификата в TrustedPeople компьютера.')


def ask(text):
    return ctypes.windll.user32.MessageBoxW(None,text,TITLE,0x124)==6


def cleanup_certificate():
    if not OWNED.is_file() or OWNED.read_text(encoding='ascii').strip()!=THUMB:
        return
    if run_ps(TRUST)=='trusted':
        if not ask('Удалить из TrustedPeople компьютера сертификат SledPhoto Local Explorer?\n\nЭто повлияет на все профили Windows. Если в других профилях тоже установлено это меню, оставьте сертификат.'):
            return
        _certutil(['-delstore','TrustedPeople',THUMB])
        if run_ps(TRUST)!='untrusted':
            raise RuntimeError('Windows не подтвердила удаление сертификата.')
    OWNED.unlink(missing_ok=True)


def remove_menu():
    verify()
    result=run_ps(REMOVE)
    cleanup_certificate()
    return result


def install_menu(interactive=False):
    if sys.getwindowsversion().build<22000:
        raise RuntimeError('Для этого меню нужна Windows 11.')
    verify()
    import install
    install.prepare()
    status=run_ps(CHECK)
    if status=='untrusted':
        if not interactive:
            raise RuntimeError('0x800B0109. Для установки сертификата запустите Menu.cmd с диалогом подтверждения.')
        add_certificate()
    if status!='ready':
        if status not in ('trusted','untrusted'):
            raise RuntimeError('Не удалось определить состояние пакета.')
        if run_ps(ADD)!='ready':
            raise RuntimeError('Не удалось проверить регистрацию в Windows.')
    if subprocess.run([str(BASE/'Sled.exe'),'--check'],cwd=BASE,timeout=10).returncode:
        raise RuntimeError('Пакет зарегистрирован, но программа запуска не нашла Python.')
    return 'already' if status=='ready' else 'added'


def main():
    message=ctypes.windll.user32.MessageBoxW
    prompt=('Добавить «Отследить фото» в основное меню Проводника?\n\n'
            'Если сертификат подписи SledPhoto Local Explorer ещё не установлен, Windows запросит права администратора для certutil.exe. Сертификат будет добавлен в TrustedPeople компьютера для всех пользователей. Корневые сертификаты не меняются.\n\n'
            'Расширение регистрируется только для вашей учётной записи. При включённом автопоиске копия выбранного фото отправляется внешним сервисам.')
    if not ask(prompt):
        return 0
    try:
        result=install_menu(interactive=True)
        note='Команда уже зарегистрирована.' if result=='already' else 'Windows подтвердила регистрацию расширения.'
        message(None,note+'\n\nЩёлкните правой кнопкой на одном JPG или PNG. Если меню не обновилось, сохраните работу и повторно войдите в Windows.',TITLE,64)
        return 0
    except Exception as exc:
        note=str(exc)[:460]
        if OWNED.exists():
            note+='\n\nСертификат отмечен как добавленный. При необходимости его можно удалить отдельно через RemoveCertificate.cmd.'
        message(None,'Не удалось завершить настройку меню.\n\n'+note,TITLE,16)
        return 1


if __name__=='__main__':
    if sys.argv[1:]==['--install-current-user']:
        try:
            print(install_menu())
        except Exception as exc:
            print(str(exc),file=sys.stderr)
            sys.exit(1)
    elif sys.argv[1:]==['--remove-certificate']:
        try:
            cleanup_certificate()
        except Exception as exc:
            ctypes.windll.user32.MessageBoxW(None,str(exc),TITLE,16)
            sys.exit(1)
    elif len(sys.argv)==1:
        sys.exit(main())
    else:
        sys.exit('Usage: menu_setup.py [--install-current-user|--remove-certificate]')
