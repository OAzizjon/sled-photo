"""Read-only diagnostic for the registered Explorer command, without Invoke."""
import ctypes as c
import json
from pathlib import Path
import uuid

P = c.c_void_p
OUT = c.POINTER(P)
HRESULT = c.c_long
DWORD = c.c_uint32
GUID = c.c_ubyte * 16
REF = c.POINTER(GUID)


def guid(value):
    return GUID.from_buffer_copy(uuid.UUID(value).bytes_le)


COMMAND = guid('793622e8-9d78-4b83-ba8d-256222f1506e')
IID_COMMAND = guid('a08ce4d0-fa25-44ab-b57c-c7b1c323e0b9')
IID_ITEM = guid('43826d1e-e718-42ee-bc55-a1e261c37bfe')
IID_ARRAY = guid('b63ea76d-1f85-456f-a19c-48159efa858b')


def method(obj, index, result, *args):
    table = c.cast(obj, c.POINTER(c.POINTER(P))).contents
    return c.WINFUNCTYPE(result, P, *args)(table[index])


def function(dll, name, result, *args):
    return c.WINFUNCTYPE(result, *args)((name, dll))


def probe():
    """Return JSON-serializable activation, PNG visibility and title diagnostics."""
    ole = c.WinDLL('ole32.dll')
    shell = c.WinDLL('shell32.dll')
    result = {'ok': False, 'bits': c.sizeof(P)*8, 'calls': {}}
    init = function(ole, 'CoInitializeEx', HRESULT, P, DWORD)
    uninit = function(ole, 'CoUninitialize', None)
    free = function(ole, 'CoTaskMemFree', None, P)
    activate = function(ole, 'CoCreateInstance', HRESULT, REF, P, DWORD, REF, OUT)
    make_item = function(shell, 'SHCreateItemFromParsingName', HRESULT, c.c_wchar_p, P, REF, OUT)
    make_array = function(shell, 'SHCreateShellItemArrayFromShellItem', HRESULT, P, REF, OUT)
    command, item, items = P(), P(), P()

    def success(name, hr):
        result['calls'][name] = f'0x{hr & 0xffffffff:08X}'
        return hr >= 0

    initialized = success('CoInitializeEx', init(None, 2))  # STA
    if not initialized:
        return result
    try:
        # A packaged SurrogateServer is hosted by COM, not loaded from a local DLL here.
        if not success('CoCreateInstance', activate(COMMAND, None, 4, IID_COMMAND, c.byref(command))):
            return result
        path = str(Path(__file__).resolve().with_name('demo.png'))
        if not success('SHCreateItemFromParsingName', make_item(path, None, IID_ITEM, c.byref(item))):
            return result
        if not success('SHCreateShellItemArrayFromShellItem', make_array(item, IID_ARRAY, c.byref(items))):
            return result
        get_state = method(command, 7, HRESULT, P, c.c_int, c.POINTER(DWORD))
        for slow, name in enumerate(('fast', 'slow')):
            state = DWORD(0xffffffff)
            if success('GetState.'+name, get_state(command, items, slow, c.byref(state))):
                result[name] = {0:'enabled', 1:'disabled', 2:'hidden'}.get(state.value, state.value)
        for slot, name in ((3, 'GetTitle'), (4, 'GetIcon')):
            value = P()
            try:
                if success(name, method(command, slot, HRESULT, P, OUT)(command, items, c.byref(value))):
                    result[name] = c.wstring_at(value) if value else ''
            finally:
                if value:
                    free(value)
        result['ok'] = bool(result.get('GetTitle') and result.get('fast') == result.get('slow') == 'enabled')
        return result
    finally:
        for obj in (items, item, command):
            if obj:
                method(obj, 2, DWORD)(obj)  # IUnknown::Release
        uninit()


if __name__ == '__main__':
    report = probe()
    print(json.dumps(report))
    raise SystemExit(0 if report['ok'] else 1)
